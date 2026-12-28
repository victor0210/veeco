"""Pre-dispatch multi-signal project (`line`) routing analysis and correction learning.

Resolves which project line a newly submitted Bot / workbench task belongs to
*before* flow inference, silent collaboration routing, and candidate creation:

  Layer 0: Explicit locked scope (user-selected line filter / sub-bot line)
  Layer 1: Direct high-precision signals (line name/id, unique name/root_path
           segments, mentioned/attached repo paths & files, routing habits,
           learned user reassignment corrections)
  Layer 2: Dynamic per-project lexical profile (BM25/IDF over repo docs,
           line instructions, goals, knowledge sources, task context cards,
           and recent task history)
  Layer 3: Soft context signals (focused matter line, deictic/screenshot
           continuity within the same Bot thread)
  Layer 4: Calibrated confidence decision + fallback to `personal`, plus
           1-click reassignment (`reassign_task_line`) that updates all
           linked records and feeds back into routing memory.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any
from uuid import uuid4

from . import line_context, task_titles
from .store import Problem, event, now, one, pack, rows

TASK_LINE_ROUTING_META_PREFIX = "task_line_routing:"
LINE_ROUTING_CORRECTIONS_KEY = "line_routing:corrections"
DEFAULT_AUTO_CONFIRM_SEC = 10

_PROFILE_CACHE_TTL_SEC = 45.0
_REPO_INDEX_CACHE_TTL_SEC = 90.0
_LLM_ROUTE_CACHE_TTL_SEC = 30.0
_PROFILE_LOCK = threading.Lock()
_PROFILE_CACHE: dict[str, tuple[float, int, dict[str, Any]]] = {}
_REPO_INDEX_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_OCR_CACHE: dict[tuple[str, int, int], tuple[str, str]] = {}
_IMAGE_ENCODE_CACHE: dict[tuple[str, int, int, int, int], tuple[str, str]] = {}
_TESSERACT_LANGS_CACHE: dict[str, list[str]] = {}
_LLM_ROUTE_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CACHE_EPOCH = 0

_UPLOAD_ID_RE = re.compile(r"^[0-9a-f]{24}$")
_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".heic", ".heif"})
_MAX_OCR_CHARS_PER_IMG = 1400
_MAX_OCR_CHARS_TOTAL = 2400
_SOFT_ONLY_SIGNAL_KINDS = frozenset({"thread_continuity", "recent_active"})
_SOFT_CONTEXT_SIGNAL_KINDS = frozenset({"thread_continuity", "recent_active", "focused_context", "soft_scope"})
_HARD_SIGNAL_KINDS = frozenset({"explicit_name", "alias_segment", "path_match", "file_match", "habit_match"})
_IMAGE_HARD_SIGNAL_KINDS = frozenset({"explicit_name", "alias_segment", "path_match", "file_match"})
_OCR_HARD_SIGNAL_KINDS = frozenset({"ocr_name", "ocr_alias", "ocr_file", "ocr_habit"})
_VALID_SUGGESTED_FLOWS = frozenset({"quick", "brief", "build", "research", "ask"})
_FLOW_SYNONYMS = {
    "debug": "build",
    "fix": "build",
    "code": "build",
    "dev": "build",
    "implement": "build",
    "chat": "quick",
    "qa": "quick",
    "simple": "quick",
    "ask": "ask",
    "plan": "brief",
    "design": "brief",
    "doc": "brief",
    "write": "brief",
    "consult": "brief",
    "analyze": "research",
    "survey": "research",
    "compare": "research",
    "report": "research",
}
_VALID_SUGGESTED_TIERS = frozenset({"L0", "L1", "L2", "L3"})
_VALID_SUGGESTED_DOMAINS = frozenset({"browser", "vision", "code", "analysis", "quick"})
_DOMAIN_SYNONYMS = {
    "dev": "code",
    "coding": "code",
    "debug": "code",
    "fix": "code",
    "engineering": "code",
    "gui": "browser",
    "desktop": "browser",
    "web": "browser",
    "cua": "browser",
    "image": "vision",
    "screenshot": "vision",
    "multimodal": "vision",
    "research": "analysis",
    "plan": "analysis",
    "writing": "analysis",
    "doc": "analysis",
    "chat": "quick",
    "qa": "quick",
    "simple": "quick",
}
_TRIVIAL_QUICK_RE = re.compile(
    r"^(?:hi|hello|hey|ping|ok|okay|thanks|thx|test\d*|你好|您好|哈喽|嗨|在吗|在不在|早|早安|晚上好|晚安|谢谢|感谢|好的|收到|试试|测试|123)$",
    re.I,
)
_CLI_LOW_SUFFIXES = ("-xhigh", "-high", "-medium", "-low", "-max")

_MAC_VISION_OCR_JXA = """
ObjC.import("Vision");
ObjC.import("Foundation");
function run(argv) {
  var results = [];
  var supportedLangs = null;
  for (var idx = 0; idx < argv.length; idx++) {
    var p = String(argv[idx] || "");
    if (!p) { results.push(""); continue; }
    try {
      var url = $.NSURL.fileURLWithPath(p);
      var req = $.VNRecognizeTextRequest.alloc.init;
      req.recognitionLevel = 0;
      req.usesLanguageCorrection = true;
      if (req.respondsToSelector("setAutomaticallyDetectsLanguage:")) {
        req.automaticallyDetectsLanguage = true;
      }
      if (supportedLangs === null) {
        var langErr = Ref();
        var sup = req.supportedRecognitionLanguagesAndReturnError(langErr);
        supportedLangs = (sup && !sup.isNil() && sup.count > 0) ? sup : false;
      }
      if (supportedLangs) {
        req.recognitionLanguages = supportedLangs;
      }
      var handler = $.VNImageRequestHandler.alloc.initWithURLOptions(url, $({}));
      var err = Ref();
      var ok = handler.performRequestsError($([req]), err);
      var lines = [];
      if (ok) {
        var obsList = req.results;
        if (obsList && !obsList.isNil()) {
          for (var i = 0; i < obsList.count; i++) {
            var cands = obsList.objectAtIndex(i).topCandidates(1);
            if (cands && !cands.isNil() && cands.count > 0) {
              var s = ObjC.unwrap(cands.objectAtIndex(0).string);
              if (s) lines.push(String(s));
            }
          }
        }
      }
      results.push(lines.join("\\n"));
    } catch (e) {
      results.push("");
    }
  }
  return JSON.stringify({ok: true, texts: results});
}
""".strip()

_GENERIC_SEGMENTS = frozenset({
    "app", "apps", "src", "web", "api", "lib", "libs", "pkg", "bin", "doc", "docs",
    "test", "tests", "data", "work", "proj", "project", "projects", "repo", "repos",
    "main", "master", "home", "user", "users", "desktop", "documents", "downloads",
    "personal", "default", "common", "shared", "service", "services", "client",
    "server", "backend", "frontend", "mobile", "admin", "portal", "www", "dev",
    "prod", "staging", "local", "tmp", "temp", "var", "opt", "code", "workspace",
})

_GENERIC_FILENAMES = frozenset({
    "index.html", "index.js", "index.ts", "index.tsx", "main.py", "main.js", "main.ts",
    "app.py", "app.js", "app.css", "readme.md", "agents.md", "claude.md",
    "package.json", "package-lock.json", "tsconfig.json", "pyproject.toml",
    "requirements.txt", "makefile", "dockerfile", "config.json", "settings.json",
    "utils.py", "utils.js", "helpers.py", "helpers.js", "styles.css", "style.css",
    "test.py", "init.py", "__init__.py", "image.png", "screenshot.png",
})

_EN_STOPWORDS = frozenset({
    "an", "as", "at", "be", "by", "do", "go", "he", "if", "in", "is", "it",
    "me", "my", "no", "of", "ok", "on", "or", "so", "to", "up", "us", "we",
    "the", "and", "for", "with", "this", "that", "from", "have", "has", "had",
    "just", "need", "want", "will", "would", "could", "should", "can", "cant",
    "not", "but", "are", "was", "were", "been", "being", "you", "your", "our",
    "they", "them", "their", "its", "into", "onto", "about", "after", "before",
    "over", "under", "when", "where", "what", "which", "who", "how", "why",
    "all", "any", "some", "more", "most", "very", "also", "too", "here", "there",
    "now", "then", "than", "only", "like", "make", "made", "get", "got", "set",
    "put", "use", "used", "using", "see", "look", "check", "fix", "add", "update",
    "change", "please", "help", "issue", "problem", "error", "bug", "task", "todo",
    "http", "https", "www", "com", "org", "net", "png", "jpg", "jpeg", "webp",
    "gif", "svg", "pdf", "txt", "file", "image", "img", "video", "audio", "true",
    "false", "null", "none", "auto", "test", "demo", "example",
    # Common prose & web-UI boilerplate words that pollute long screenshot OCR
    "off", "out", "one", "two", "three", "both", "each", "every", "other", "such",
    "even", "still", "well", "back", "down", "much", "many", "few", "own", "real",
    "free", "full", "best", "good", "new", "old", "first", "last", "next", "open",
    "close", "start", "stop", "continue", "read", "time", "automatically", "contact",
    "sales", "pricing", "explore", "special", "products", "product", "solutions",
    "solution", "resources", "resource", "developers", "developer", "enterprise",
    "home", "tools", "tool", "click", "select", "sign", "login", "logout", "account",
    "support", "terms", "privacy", "less", "fast", "easy", "simple", "save", "view",
    "edit", "send", "copy", "share", "show", "hide", "load", "find", "keep", "take",
    "give", "work", "play", "run", "know", "able", "ready", "via", "per", "etc",
})

_CJK_STOPWORDS = frozenset({
    "一下", "一个", "一些", "一点", "一样", "一直", "一起", "已经", "以后", "以前",
    "问题", "这个", "这里", "这些", "那个", "那里", "那些", "这样", "那样", "这么",
    "可以", "可能", "还是", "但是", "不过", "而且", "或者", "因为", "所以", "如果",
    "感觉", "好像", "什么", "怎么", "为什么", "现在", "目前", "其实", "应该", "需要",
    "帮忙", "帮我", "看下", "看一下", "看看", "处理", "修改", "优化", "调整", "一下吧",
    "就是", "然后", "没有", "不是", "有点", "比较", "直接", "地方", "情况", "时候",
    "方面", "继续", "出来", "进来", "上去", "下去", "里面", "外面", "上面", "下面",
    "前面", "后面", "今天", "明天", "昨天", "刚才", "刚刚", "最近", "每次", "总是",
    "觉得", "知道", "明白", "确定", "确认", "进行", "开始", "完成", "结束", "结果",
    "内容", "东西", "事情", "工作", "个人", "个人工作", "全部", "所有", "其他", "别的",
    "如何", "是否", "能否", "能不能", "是不是", "有没有", "干嘛", "做啥", "弄一下",
    "太丑", "好丑", "好看", "不好", "太慢", "很快", "自动", "手动", "重新", "再次",
    "起来", "看起来", "看似", "看起", "使用", "实际", "遇到", "不断", "按照", "首先", "其次",
    "关于", "之前", "之后", "初步", "判断", "分析", "分配", "去掉", "删掉", "多余",
    "应该", "不会", "回来", "稍微", "感觉", "到底", "比较",
})

_CJK_SPLIT_CHARS_RE = re.compile(
    r"[的了呢吗吧呀哦嗯啊嘛啦着过在和与及或把被让给向从到对为于以就也都还再又很太更最挺真好坏多小大新旧我你他她它们这那些个点是有会要能可没不啥么样其并且只但而因所如若已正将]+",
)
_CJK_FILLER_PHRASE_RE = re.compile(
    r"(?:一下子|一下|一个|一些|一点|一样|一直|一起|一大坨|一次|一遍|看下|看看|排查|帮我|帮忙|请问)",
)
_ASCII_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_./-]{1,48}")
_MULTILINGUAL_WORD_RE = re.compile(
    r"[A-Za-z\u00c0-\u024f\u1e00-\u1eff]{2,48}"
    r"|[\u3040-\u30ff]{2,32}"
    r"|[\uac00-\ud7af]{2,32}"
    r"|[\u0400-\u04ff]{2,48}"
    r"|[\u0600-\u06ff]{2,48}"
    r"|[\u0e00-\u0e7f]{2,48}"
)
_FILE_REF_RE = re.compile(
    r"(?<![A-Za-z0-9_])([A-Za-z0-9_./-]+\.(?:py|js|mjs|cjs|ts|tsx|jsx|vue|svelte|css|scss|html|htm|md|json|yaml|yml|toml|sql|sh|swift|rs|go|java|kt|rb|php|dart|c|h|cpp))(?![A-Za-z0-9_])",
    re.I,
)
_ABS_PATH_RE = re.compile(
    r"(?:^|[\s\"'`(（【])((?:~/|/Users/|/home/|/Volumes/|/opt/|/srv/|/workspace/|/tmp/|/private/tmp/)[^\s\"'`<>()\[\]{}，。；：！？]+)"
)
_DEICTIC_CUE_RE = re.compile(
    r"(?:这里|这个|这些|这边|上面|下面|图中|截图|这张|那个|那里|刚才|刚刚|卡住|卡死|"
    r"样式|间隔|间距|对齐|底色|颜色|排版|布局|去掉|删掉|收收|微调|再优化|改一下|修一下|太丑|好丑|生硬|遮罩|hover|消失)",
    re.I,
)
_SKIP_WALK_DIRS = frozenset({
    "worktrees", ".worktrees", "node_modules", "__pycache__", "outputs", "dist",
    "build", "venv", ".venv", ".git", ".runtime", ".pnpm-store", ".pnpm", ".npm",
    ".yarn", ".next", ".nuxt", ".turbo", ".cache", "target", "Pods", ".build",
    "DerivedData", "coverage", ".pytest_cache", ".mypy_cache",
})


def invalidate_cache() -> None:
    """Bump profile cache epoch after line/context/correction mutations."""
    global _CACHE_EPOCH
    with _PROFILE_LOCK:
        _CACHE_EPOCH += 1
        _PROFILE_CACHE.clear()
        _LLM_ROUTE_CACHE.clear()
        _IMAGE_ENCODE_CACHE.clear()


def _db_cache_key(db) -> str:
    try:
        row = db.execute("PRAGMA database_list").fetchone()
        if row:
            path = str(row[2] or "").strip()
            if path:
                return path
    except Exception:
        pass
    return f"mem:{id(db)}"


def _extract_ascii_terms(text: str) -> list[str]:
    out: list[str] = []
    for m in _ASCII_TOKEN_RE.finditer(text or ""):
        raw = m.group(0).strip("._-/")
        if not raw:
            continue
        low = raw.lower()
        # Keep compound hyphenated/underscored identifiers and file names
        if len(low) >= 2 and low not in _EN_STOPWORDS and not low.isdigit():
            out.append(low)
        # Split on separators and camelCase
        parts = re.split(r"[/._-]+", raw)
        for p in parts:
            if not p:
                continue
            sub_camel = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", p).split()
            for sp in [p, *sub_camel]:
                sl = sp.strip().lower()
                if len(sl) >= 2 and sl not in _EN_STOPWORDS and not sl.isdigit():
                    out.append(sl)
    return out


def _extract_cjk_terms(text: str) -> list[str]:
    out: list[str] = []
    cleaned = _CJK_FILLER_PHRASE_RE.sub(" ", text or "")
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", cleaned):
        # Clean particle bridges to form tighter domain phrases
        chunks = [c for c in _CJK_SPLIT_CHARS_RE.split(run) if len(c) >= 2]
        for chunk in chunks:
            n = len(chunk)
            if 2 <= n <= 6:
                if chunk not in _CJK_STOPWORDS:
                    out.append(chunk)
            # Add bigrams & trigrams for compound Chinese technical phrases
            if n >= 3:
                for i in range(0, n - 1):
                    bg = chunk[i : i + 2]
                    if bg not in _CJK_STOPWORDS:
                        out.append(bg)
            if n >= 4:
                for i in range(0, n - 2):
                    tg = chunk[i : i + 3]
                    if tg not in _CJK_STOPWORDS:
                        out.append(tg)
    return out


def _extract_multilingual_terms(text: str) -> list[str]:
    out: list[str] = []
    for m in _MULTILINGUAL_WORD_RE.finditer(text or ""):
        tok = m.group(0).strip().lower()
        if len(tok) < 2:
            continue
        # Pure ASCII words are already emitted by _extract_ascii_terms
        if all(ord(ch) < 128 for ch in tok):
            continue
        out.append(tok)
    return out


def extract_terms(text: str) -> list[str]:
    """Extract normalized ASCII/technical + CJK + multilingual Unicode terms for lexical scoring."""
    clean = str(text or "").strip()
    if not clean:
        return []
    return _extract_ascii_terms(clean) + _extract_cjk_terms(clean) + _extract_multilingual_terms(clean)


def _find_token_spans(token: str, text_low: str) -> list[tuple[int, int]]:
    tok = str(token or "").strip().lower()
    if len(tok) < 2 or not text_low:
        return []
    is_ascii = all(ord(ch) < 128 for ch in tok)
    if is_ascii and len(tok) <= 5 and tok.isalnum():
        # Prevent short ASCII tokens (e.g. "bot", "tkp", "core") from matching inside
        # longer ASCII words ("robot", "score"), while allowing CJK neighbors ("tkp这个").
        pat = rf"(?<![a-z0-9]){re.escape(tok)}(?![a-z0-9])"
        return [(m.start(), m.end()) for m in re.finditer(pat, text_low)]
    spans: list[tuple[int, int]] = []
    start = 0
    tlen = len(tok)
    while True:
        pos = text_low.find(tok, start)
        if pos < 0:
            break
        spans.append((pos, pos + tlen))
        start = pos + 1
    return spans


def _match_token_in_text(token: str, text_low: str) -> bool:
    return bool(_find_token_spans(token, text_low))


def _extract_segments(raw: str) -> list[str]:
    clean = str(raw or "").strip().lower()
    if not clean:
        return []
    segs: list[str] = []
    for part in re.split(r"[\s/_.:-]+", clean):
        p = part.strip()
        if len(p) >= 3 and p not in _GENERIC_SEGMENTS and not p.isdigit():
            if p not in segs:
                segs.append(p)
    return segs


def _compact_snippet(text: str, max_chars: int = 160) -> str:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(clean) <= max_chars:
        return clean
    return clean[: max(1, max_chars - 1)].rstrip() + "…"


def _extract_doc_summary(doc_items: list[tuple[str, str]], max_chars: int = 180) -> str:
    """Extract a concise human-readable summary from README/AGENTS/CLAUDE/package.json."""
    chunks: list[str] = []
    seen: set[str] = set()
    for fname, raw_txt in doc_items:
        if not raw_txt:
            continue
        if fname == "package.json":
            try:
                pkg = json.loads(raw_txt)
                if isinstance(pkg, dict):
                    desc = _compact_snippet(str(pkg.get("description") or ""), 120)
                    if desc and desc not in seen:
                        seen.add(desc)
                        chunks.append(desc)
            except ValueError:
                pass
            continue
        in_code = False
        for raw_ln in raw_txt.splitlines():
            ln = raw_ln.strip()
            if ln.startswith("```"):
                in_code = not in_code
                continue
            if in_code or not ln or ln.startswith(("---", "===", "![", "<img", "<!--", "|")):
                continue
            ln = re.sub(r"^#+\s*", "", ln)
            ln = re.sub(r"^>\s*", "", ln)
            ln = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", ln)
            ln = re.sub(r"[`*_]+", "", ln).strip()
            if len(ln) < 4:
                continue
            if ln not in seen:
                seen.add(ln)
                chunks.append(ln)
            if sum(len(c) for c in chunks) >= max_chars:
                break
        if sum(len(c) for c in chunks) >= max_chars:
            break
    return _compact_snippet("；".join(chunks), max_chars)


def _scan_repo_index(root_path: str) -> dict[str, Any]:
    """Fast bounded shallow scan of a project's root_path (doc excerpts + filenames)."""
    clean_root = str(root_path or "").strip()
    if not clean_root:
        return {"doc_text": "", "doc_summary": "", "rel_files": set(), "basenames": set()}
    now_t = time.monotonic()
    with _PROFILE_LOCK:
        cached = _REPO_INDEX_CACHE.get(clean_root)
        if cached and (now_t - cached[0]) < _REPO_INDEX_CACHE_TTL_SEC:
            return cached[1]

    p = Path(clean_root)
    if not p.is_dir():
        res = {"doc_text": "", "doc_summary": "", "rel_files": set(), "basenames": set()}
        with _PROFILE_LOCK:
            _REPO_INDEX_CACHE[clean_root] = (now_t, res)
        return res

    # Read bounded excerpts from standard repo docs
    doc_parts: list[str] = []
    doc_items: list[tuple[str, str]] = []
    budget = 6000
    for fname in ("README.md", "AGENTS.md", "CLAUDE.md", "package.json", "pyproject.toml"):
        if budget <= 0:
            break
        fp = p / fname
        try:
            if fp.is_file():
                raw = fp.read_bytes()[: min(4096, budget)]
                txt = raw.decode("utf-8", errors="ignore").strip()
                if txt:
                    doc_parts.append(txt)
                    doc_items.append((fname, txt))
                    budget -= len(txt)
        except OSError:
            continue

    rel_files: set[str] = set()
    basenames: set[str] = set()
    max_files = 350
    max_depth = 2
    try:
        stack: list[tuple[Path, str, int]] = [(p, "", 0)]
        while stack and len(rel_files) < max_files:
            cur_dir, rel_pref, depth = stack.pop()
            try:
                entries = list(os.scandir(cur_dir))
            except OSError:
                continue
            for entry in entries:
                name = entry.name
                if name.startswith(".") and name not in (".github", ".agents"):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if name in _SKIP_WALK_DIRS:
                        continue
                    if depth < max_depth:
                        sub_rel = f"{rel_pref}/{name}" if rel_pref else name
                        stack.append((Path(entry.path), sub_rel, depth + 1))
                elif entry.is_file(follow_symlinks=False):
                    low_name = name.lower()
                    sub_rel = f"{rel_pref}/{name}".lower() if rel_pref else low_name
                    rel_files.add(sub_rel)
                    if low_name not in _GENERIC_FILENAMES and "." in low_name:
                        basenames.add(low_name)
                    if len(rel_files) >= max_files:
                        break
    except OSError:
        pass

    res = {
        "doc_text": "\n".join(doc_parts),
        "doc_summary": _extract_doc_summary(doc_items, max_chars=180),
        "rel_files": rel_files,
        "basenames": basenames,
    }
    with _PROFILE_LOCK:
        _REPO_INDEX_CACHE[clean_root] = (now_t, res)
    return res


def _load_corrections(db) -> dict[str, Any]:
    try:
        row = db.execute("SELECT value FROM meta WHERE key=?", (LINE_ROUTING_CORRECTIONS_KEY,)).fetchone()
        if row and row[0]:
            parsed = json.loads(row[0])
            if isinstance(parsed, dict):
                return parsed
    except Exception:
        pass
    return {"token_weights": {}, "recent": []}


def _save_corrections(db, state: dict[str, Any]) -> None:
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (LINE_ROUTING_CORRECTIONS_KEY, pack(state)),
    )
    invalidate_cache()


def record_routing_correction(
    db,
    text: str,
    old_line: str,
    new_line: str,
    *,
    item_id: str = "",
) -> dict[str, Any]:
    """Learn from user manual project reassignment so future similar prompts route accurately."""
    clean_new = str(new_line or "").strip()
    clean_old = str(old_line or "").strip()
    if not clean_new or clean_new == clean_old:
        return {"recorded": False}
    terms = []
    seen = set()
    for t in extract_terms(text):
        if len(t) >= 2 and t not in seen:
            seen.add(t)
            terms.append(t)
        if len(terms) >= 18:
            break
    state = _load_corrections(db)
    tw = state.setdefault("token_weights", {})
    if not isinstance(tw, dict):
        tw = {}
        state["token_weights"] = tw
    for term in terms:
        bucket = tw.get(term)
        if not isinstance(bucket, dict):
            bucket = {}
        bucket[clean_new] = round(min(6.0, float(bucket.get(clean_new) or 0.0) + 1.4), 2)
        if clean_old and clean_old != "personal" and clean_old in bucket:
            next_old = round(max(0.0, float(bucket.get(clean_old) or 0.0) - 0.7), 2)
            if next_old <= 0.05:
                bucket.pop(clean_old, None)
            else:
                bucket[clean_old] = next_old
        tw[term] = bucket
    # Keep token_weights bounded
    if len(tw) > 600:
        ranked = sorted(tw.items(), key=lambda kv: max((float(v) for v in kv[1].values()), default=0.0), reverse=True)
        state["token_weights"] = dict(ranked[:500])
    recent = state.get("recent")
    if not isinstance(recent, list):
        recent = []
    _stabilize_routing_correction_ids(recent)
    recent.append({
        "id": f"rc_{uuid4().hex}",
        "item_id": str(item_id or ""),
        "from": clean_old,
        "to": clean_new,
        "terms": terms,
        "at": now(),
    })
    state["recent"] = recent[-60:]
    _save_corrections(db, state)
    return {"recorded": True, "terms": terms[:8]}


def _dedup_readable_terms(raw_terms: list[Any], *, limit: int = 5) -> list[str]:
    """Collapse overlapping CJK n-gram substrings so routing hints read naturally."""
    cleaned: list[str] = []
    for t in raw_terms or []:
        s = str(t or "").strip()
        if len(s) >= 2 and s not in cleaned:
            cleaned.append(s)
    # Prefer longer composite phrases when a 2-char bigram is strictly inside a longer term
    by_len = sorted(cleaned, key=len, reverse=True)
    kept: list[str] = []
    for cand in by_len:
        if any(cand != longer and cand in longer for longer in kept):
            continue
        kept.append(cand)
    # Preserve original appearance order
    kept_set = set(kept)
    ordered = [t for t in cleaned if t in kept_set]
    return ordered[: max(1, int(limit or 5))]


def _routing_correction_id(entry: dict[str, Any], index: int) -> str:
    return str(entry.get("id") or f"rc_{int(entry.get('at') or 0)}_{index}")


def _stabilize_routing_correction_ids(recent: list) -> None:
    for idx, entry in enumerate(recent):
        if isinstance(entry, dict) and not entry.get("id"):
            entry["id"] = _routing_correction_id(entry, idx)


def list_routing_corrections(db, *, line: str = "", limit: int = 20) -> list[dict[str, Any]]:
    """Return human-readable project reassignment rules learned from user manual switches."""
    state = _load_corrections(db)
    recent = state.get("recent")
    if not isinstance(recent, list) or not recent:
        return []
    line_names = {
        str(r["id"]): str(r["name"] or r["id"])
        for r in rows(db, "SELECT id, name FROM lines")
    }
    clean_line = str(line or "").strip()
    out: list[dict[str, Any]] = []
    for idx in range(len(recent) - 1, -1, -1):
        entry = recent[idx]
        if not isinstance(entry, dict):
            continue
        to_line = str(entry.get("to") or "").strip()
        from_line = str(entry.get("from") or "").strip()
        if not to_line:
            continue
        if clean_line and to_line != clean_line and from_line != clean_line:
            continue
        terms = _dedup_readable_terms(entry.get("terms") or [], limit=5)
        if not terms:
            continue
        at_ts = int(entry.get("at") or 0)
        out.append({
            "id": _routing_correction_id(entry, idx),
            "revision": int(entry.get("revision") or 0),
            "index": idx,
            "at": at_ts,
            "item_id": str(entry.get("item_id") or ""),
            "from_line": from_line,
            "from_name": line_names.get(from_line, from_line),
            "to_line": to_line,
            "to_name": line_names.get(to_line, to_line),
            "terms": terms,
            "editable_terms": entry.get("terms") or [],
        })
        if len(out) >= max(1, min(int(limit or 20), 60)):
            break
    return out


def _find_routing_correction(recent: list, corr_id: str) -> int:
    for idx, entry in enumerate(recent):
        if isinstance(entry, dict) and _routing_correction_id(entry, idx) == corr_id:
            return idx
    return -1


def _remove_correction_boost(weights: dict, term: str, line: str) -> float:
    bucket = weights.get(term)
    if not isinstance(bucket, dict) or line not in bucket:
        return 0.0
    weight = float(bucket[line])
    remaining = round(max(0.0, weight - 1.4), 2)
    if remaining <= 0.05:
        bucket.pop(line)
    else:
        bucket[line] = remaining
    if not bucket:
        weights.pop(term)
    return weight - remaining


def update_routing_correction(db, corr_id: str, *, to_line: str, terms: Any, revision: Any) -> None:
    """Retain selected learned terms and move their weight with the target project."""
    state = _load_corrections(db)
    recent = state.get("recent") or []
    index = _find_routing_correction(recent, corr_id)
    if index < 0:
        raise Problem("项目路由纠偏已不存在", 404)
    entry = recent[index]
    current_revision = int(entry.get("revision") or 0)
    if revision != current_revision:
        raise Problem("项目路由纠偏已变更，请刷新后重试", 409)
    if not to_line or not one(db, "SELECT id FROM lines WHERE id=?", (to_line,)):
        raise Problem("请选择有效的目标项目", 400)
    previous_terms = entry.get("terms") or []
    if not isinstance(terms, list) or not terms or any(
        not isinstance(term, str) or term not in previous_terms for term in terms
    ):
        raise Problem("请至少保留一个已有关键词", 400)
    retained = [term for term in previous_terms if term in terms]
    previous_line = str(entry.get("to") or "")
    if previous_line == to_line and retained == previous_terms:
        return
    weights = state.setdefault("token_weights", {})
    for term in previous_terms:
        if term in retained and previous_line == to_line:
            continue
        removed = _remove_correction_boost(weights, term, previous_line)
        if removed and term in retained:
            bucket = weights.setdefault(term, {})
            bucket[to_line] = round(min(6.0, float(bucket.get(to_line) or 0.0) + removed), 2)
    entry.update(to=to_line, terms=retained, revision=current_revision + 1)
    _save_corrections(db, state)


def delete_routing_correction(db, corr_id: str) -> dict[str, Any]:
    """Remove a learned routing correction and roll back its token weight boost."""
    raw_id = str(corr_id or "").strip()
    state = _load_corrections(db)
    recent = state.get("recent") or []
    target_idx = _find_routing_correction(recent, raw_id)
    if target_idx < 0:
        return {"deleted": False}
    # Preserve legacy identifiers when removing an entry shifts the list.
    _stabilize_routing_correction_ids(recent)
    removed = recent.pop(target_idx)
    tw = state.get("token_weights")
    if isinstance(tw, dict):
        to_line = str(removed.get("to") or "").strip()
        for term in removed.get("terms") or []:
            _remove_correction_boost(tw, term, to_line)
    state["recent"] = recent
    _save_corrections(db, state)
    return {"deleted": True, "id": raw_id}


def _build_project_profiles(db) -> dict[str, Any]:
    """Build or retrieve cached per-line profiles + cross-project IDF table."""
    ckey = _db_cache_key(db)
    now_t = time.monotonic()
    with _PROFILE_LOCK:
        cached = _PROFILE_CACHE.get(ckey)
        if cached and cached[1] == _CACHE_EPOCH and (now_t - cached[0]) < _PROFILE_CACHE_TTL_SEC:
            return cached[2]

    all_lines = rows(db, "SELECT id, name FROM lines ORDER BY id='personal' DESC, name ASC")
    line_names: dict[str, str] = {str(r["id"]): str(r["name"] or r["id"]) for r in all_lines}
    line_ids = [str(r["id"]) for r in all_lines]

    # Fetch line_contexts
    ctx_map: dict[str, dict[str, str]] = {}
    try:
        for r in rows(db, "SELECT line, root_path, instructions FROM line_contexts"):
            ctx_map[str(r["line"])] = {
                "root_path": str(r["root_path"] or "").strip(),
                "instructions": str(r["instructions"] or "").strip(),
            }
    except sqlite3.OperationalError:
        pass

    profiles: dict[str, dict[str, Any]] = {}
    segment_owners: dict[str, set[str]] = {}
    basename_owners: dict[str, set[str]] = {}
    doc_freq: dict[str, int] = {}

    for lid in line_ids:
        lname = line_names[lid]
        ctx = ctx_map.get(lid, {})
        root_path = ctx.get("root_path", "")
        instructions = ctx.get("instructions", "")

        segs: set[str] = set()
        if lid != "personal":
            segs.update(_extract_segments(lname))
            if root_path:
                base = Path(root_path).name.strip().lower()
                if len(base) >= 3 and base not in _GENERIC_SEGMENTS:
                    segs.add(base)
                segs.update(_extract_segments(base))
            for s in segs:
                segment_owners.setdefault(s, set()).add(lid)

        repo_idx = _scan_repo_index(root_path) if (root_path and lid != "personal") else {
            "doc_text": "",
            "doc_summary": "",
            "rel_files": set(),
            "basenames": set(),
        }
        if lid != "personal":
            for bn in repo_idx["basenames"]:
                basename_owners.setdefault(bn, set()).add(lid)

        term_tf: dict[str, float] = {}
        goal_titles: list[str] = []
        kb_titles: list[str] = []
        recent_titles: list[str] = []

        def _add_terms(txt: str, weight: float) -> None:
            if not txt:
                return
            seen_local: dict[str, int] = {}
            for t in extract_terms(txt):
                seen_local[t] = seen_local.get(t, 0) + 1
            for t, cnt in seen_local.items():
                # Sublinear TF per document source
                term_tf[t] = term_tf.get(t, 0.0) + weight * (1.0 + math.log1p(cnt - 1))

        if lid != "personal":
            _add_terms(lname, 3.0)
            _add_terms(instructions, 1.8)
            _add_terms(repo_idx["doc_text"], 1.5)

            # Goals
            try:
                for g in rows(db, "SELECT title, metric FROM goals WHERE line=? LIMIT 30", (lid,)):
                    gt = _compact_snippet(str(g["title"] or ""), 48)
                    if gt and gt not in goal_titles and len(goal_titles) < 4:
                        goal_titles.append(gt)
                    _add_terms(f"{g['title'] or ''} {g['metric'] or ''}", 1.5)
            except sqlite3.OperationalError:
                pass

            # Knowledge sources (schema columns: name, locator, content, enabled)
            try:
                for ks in rows(
                    db,
                    "SELECT name, locator, substr(content, 1, 240) AS content_snip FROM knowledge_sources WHERE line=? AND enabled=1 LIMIT 40",
                    (lid,),
                ):
                    kt = _compact_snippet(str(ks["name"] or ""), 40)
                    if kt and kt not in kb_titles and len(kb_titles) < 4:
                        kb_titles.append(kt)
                    _add_terms(f"{ks['name'] or ''} {ks['locator'] or ''} {ks['content_snip'] or ''}", 1.3)
            except sqlite3.OperationalError:
                pass

            # Task context cards
            try:
                for cc in rows(
                    db,
                    "SELECT goal, intent, entities_json, touched_files_json FROM task_context_cards WHERE line=? ORDER BY updated DESC LIMIT 50",
                    (lid,),
                ):
                    extra = f"{cc['goal'] or ''} {cc['intent'] or ''} {cc['entities_json'] or ''} {cc['touched_files_json'] or ''}"
                    _add_terms(extra, 1.3)
            except sqlite3.OperationalError:
                pass

            # Recent tasks / candidates (recency-weighted, capped at 80)
            try:
                recent_cands = rows(
                    db,
                    "SELECT title, substr(body, 1, 240) AS body_snip FROM candidates WHERE line=? ORDER BY created DESC LIMIT 80",
                    (lid,),
                )
                total_c = max(1, len(recent_cands))
                for idx, rc in enumerate(recent_cands):
                    decay = 1.2 - 0.55 * (idx / total_c)
                    rt_title = _compact_snippet(str(rc["title"] or ""), 44)
                    if rt_title and rt_title not in recent_titles and len(recent_titles) < 3:
                        recent_titles.append(rt_title)
                    _add_terms(str(rc["title"] or ""), 1.05 * decay)
                    _add_terms(str(rc["body_snip"] or ""), 0.45 * decay)
            except sqlite3.OperationalError:
                pass

            # Normalize TF by project document volume so small projects compete fairly with large ones
            if term_tf:
                norm_denom = math.sqrt(sum(v * v for v in term_tf.values())) or 1.0
                # Blend L2-normalized weight with saturated raw presence
                scaled_tf: dict[str, float] = {}
                for t, v in term_tf.items():
                    scaled_tf[t] = (v / (v + 2.2)) * 0.65 + min(1.0, (v / norm_denom) * 6.5) * 0.35
                    doc_freq[t] = doc_freq.get(t, 0) + 1
                term_tf = scaled_tf

        profiles[lid] = {
            "id": lid,
            "name": lname,
            "root_path": root_path,
            "instructions": _compact_snippet(instructions, 200),
            "doc_summary": _compact_snippet(str(repo_idx.get("doc_summary") or ""), 180),
            "goal_titles": goal_titles,
            "knowledge_titles": kb_titles,
            "recent_tasks": recent_titles,
            "segments": segs,
            "rel_files": repo_idx["rel_files"],
            "basenames": repo_idx["basenames"],
            "term_tf": term_tf,
        }

    # Habits bound to a specific line
    habits: list[dict[str, Any]] = []
    line_habit_hints: dict[str, list[str]] = {}
    try:
        for h in rows(
            db,
            "SELECT id, line, kind, title, match_json, instruction_text FROM bot_habits WHERE enabled=1 AND line!=''",
        ):
            h_line = str(h["line"] or "").strip()
            if not h_line or h_line not in line_names:
                continue
            try:
                mj = json.loads(h["match_json"] or "{}")
            except ValueError:
                mj = {}
            kws = mj.get("keywords") if isinstance(mj, dict) else []
            if isinstance(kws, str):
                kws = [x.strip() for x in re.split(r"[,，;；\s]+", kws) if x.strip()]
            clean_kws = [str(k).strip().lower() for k in (kws or []) if len(str(k).strip()) >= 2]
            h_title = _compact_snippet(str(h["title"] or ""), 32)
            h_instr = _compact_snippet(str(h["instruction_text"] or ""), 56)
            if clean_kws:
                habits.append({
                    "id": str(h["id"]),
                    "line": h_line,
                    "title": str(h["title"] or ""),
                    "keywords": clean_kws,
                    "instruction": h_instr,
                })
            hint_piece = h_instr or (f"{h_title}({','.join(clean_kws[:3])})" if (h_title and clean_kws) else (h_title or ",".join(clean_kws[:3])))
            if hint_piece:
                bucket = line_habit_hints.setdefault(h_line, [])
                if hint_piece not in bucket and len(bucket) < 3:
                    bucket.append(hint_piece)
    except sqlite3.OperationalError:
        pass

    for lid, h_hints in line_habit_hints.items():
        if lid in profiles:
            profiles[lid]["habit_hints"] = h_hints

    n_proj = max(1, sum(1 for lid in line_ids if lid != "personal"))
    idf: dict[str, float] = {}
    for t, df in doc_freq.items():
        idf[t] = math.log((n_proj + 1.4) / (df + 0.5)) + 0.45

    corrections = _load_corrections(db)
    bundle = {
        "line_ids": line_ids,
        "line_names": line_names,
        "profiles": profiles,
        "segment_owners": segment_owners,
        "basename_owners": basename_owners,
        "idf": idf,
        "habits": habits,
        "corrections": corrections,
    }
    with _PROFILE_LOCK:
        _PROFILE_CACHE[ckey] = (now_t, _CACHE_EPOCH, bundle)
    return bundle


def _recent_thread_project_line(db, thread_id: str, line_names: dict[str, str]) -> tuple[str, str]:
    """Find the most recent confident non-`personal` project dispatched in the same Bot thread."""
    tid = str(thread_id or "").strip()
    if not tid:
        return "", ""
    cutoff = now() - 3600  # last 60 minutes
    try:
        msgs = rows(
            db,
            "SELECT cards, created FROM agent_messages WHERE thread=? AND role='assistant' AND created>=? ORDER BY created DESC LIMIT 12",
            (tid, cutoff),
        )
    except sqlite3.OperationalError:
        return "", ""
    for m in msgs:
        try:
            cards = json.loads(m["cards"] or "[]")
        except ValueError:
            continue
        if not isinstance(cards, list):
            continue
        for c in cards:
            if not isinstance(c, dict):
                continue
            item_id = str(c.get("id") or "").strip()
            card_line = str(c.get("line") or "").strip()
            # Prefer current DB line (respects manual reassignment!)
            if item_id:
                row_c = db.execute("SELECT line, title FROM candidates WHERE id=?", (item_id,)).fetchone()
                if row_c and row_c["line"]:
                    cur_line = str(row_c["line"]).strip()
                    if cur_line and cur_line != "personal" and cur_line in line_names:
                        return cur_line, str(row_c["title"] or "")[:28]
            if card_line and card_line != "personal" and card_line in line_names:
                return card_line, ""
    return "", ""


def _recent_active_project_line(db, line_names: dict[str, str]) -> tuple[str, str]:
    """Find a very recently active non-`personal` project (last 25 min) for deictic screenshot prompts."""
    cutoff = now() - 1500
    try:
        row = db.execute(
            """SELECT c.line, c.title FROM tasks t
               JOIN candidates c ON c.id=t.id
               WHERE t.line != 'personal' AND t.updated >= ?
               ORDER BY (CASE WHEN t.status IN ('running','queued','waiting') THEN 0 ELSE 1 END), t.updated DESC
               LIMIT 1""",
            (cutoff,),
        ).fetchone()
        if row and str(row["line"]) in line_names:
            return str(row["line"]), str(row["title"] or "")[:28]
    except sqlite3.OperationalError:
        pass
    return "", ""


def _default_fallback_line(line_ids: list[str], line_names: dict[str, str]) -> tuple[str, str]:
    if "personal" in line_names:
        return "personal", line_names["personal"]
    if line_ids:
        first = line_ids[0]
        return first, line_names[first]
    return "", "工作台"


def _resolve_store_root_from_db(db, store_root: Path | str | None = None) -> Path | None:
    if store_root:
        try:
            return Path(store_root).resolve()
        except OSError:
            return None
    try:
        dblist = db.execute("PRAGMA database_list").fetchone()
        if dblist:
            db_file = dblist["file"] if isinstance(dblist, sqlite3.Row) else dblist[2]
            if db_file and db_file != ":memory:":
                return Path(db_file).resolve().parent
    except Exception:
        pass
    return None


def resolve_attachment_image_paths(
    db,
    attachment_ids: list[str] | None,
    store_root: Path | str | None = None,
) -> tuple[list[str], list[str]]:
    """Resolve uploaded image (or video poster) paths & filenames safely under `store_root/uploads`."""
    if not attachment_ids:
        return [], []
    base = _resolve_store_root_from_db(db, store_root)
    up_root = (base / "uploads").resolve() if base else None
    img_paths: list[str] = []
    filenames: list[str] = []
    seen_ids: set[str] = set()
    for raw_aid in attachment_ids:
        aid = str(raw_aid or "").strip()
        if not aid or aid in seen_ids or not _UPLOAD_ID_RE.match(aid):
            continue
        seen_ids.add(aid)
        try:
            row = db.execute("SELECT value FROM meta WHERE key=?", (f"upload:{aid}",)).fetchone()
        except sqlite3.OperationalError:
            continue
        if not row or not row[0]:
            continue
        try:
            umeta = json.loads(row[0])
        except ValueError:
            continue
        if not isinstance(umeta, dict):
            continue
        fname = str(umeta.get("filename") or "").strip()
        if fname:
            filenames.append(fname)
        if not base or not up_root:
            continue
        mime = str(umeta.get("mime") or "").lower()
        kind = str(umeta.get("kind") or "").lower()
        rel = str(umeta.get("rel") or "").strip()
        poster_rel = str(umeta.get("poster_rel") or "").strip()
        cand_rel = ""
        if kind == "image" or mime.startswith("image/"):
            cand_rel = rel
        elif poster_rel:
            cand_rel = poster_rel
        if not cand_rel:
            continue
        try:
            full = (base / cand_rel).resolve()
            if full.is_relative_to(up_root) and full.is_file():
                img_paths.append(str(full))
        except OSError:
            continue
    return img_paths, filenames


def _clean_ocr_text(raw: str, max_chars: int = _MAX_OCR_CHARS_PER_IMG) -> str:
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in str(raw or "").splitlines()]
    kept = [ln for ln in lines if ln]
    joined = "\n".join(kept).strip()
    if len(joined) > max_chars:
        joined = joined[:max_chars].rstrip()
    return joined


def _ocr_images_apple_vision(paths: list[str], timeout_sec: float = 4.5) -> tuple[list[str], str]:
    if sys.platform != "darwin" or not paths:
        return ["" for _ in paths], "none"
    try:
        proc = subprocess.run(
            ["osascript", "-l", "JavaScript", "-e", _MAC_VISION_OCR_JXA, *paths],
            capture_output=True,
            text=True,
            timeout=max(1.5, float(timeout_sec)),
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            parsed = json.loads(proc.stdout.strip())
            if isinstance(parsed, dict) and parsed.get("ok") and isinstance(parsed.get("texts"), list):
                raw_texts = [str(x or "") for x in parsed["texts"]]
                while len(raw_texts) < len(paths):
                    raw_texts.append("")
                return raw_texts[: len(paths)], "apple_vision"
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return ["" for _ in paths], "none"


_TESSERACT_NON_TEXT_LANGS = frozenset({"osd", "equ", "snum"})


def _list_tesseract_languages(tess: str, *, timeout_sec: float = 2.0) -> list[str]:
    with _PROFILE_LOCK:
        cached = _TESSERACT_LANGS_CACHE.get(tess)
        if cached is not None:
            return list(cached)
    langs: list[str] = []
    try:
        proc = subprocess.run(
            [tess, "--list-langs"],
            capture_output=True,
            text=True,
            timeout=max(0.2, min(2.0, float(timeout_sec))),
            check=False,
        )
        if proc.returncode == 0:
            raw_out = f"{proc.stdout or ''}\n{proc.stderr or ''}"
            for line in raw_out.splitlines():
                code = line.strip()
                if not code or " " in code or ":" in code or "/" in code:
                    continue
                if code.lower() in _TESSERACT_NON_TEXT_LANGS:
                    continue
                if code not in langs:
                    langs.append(code)
    except (OSError, subprocess.SubprocessError):
        langs = []
    with _PROFILE_LOCK:
        _TESSERACT_LANGS_CACHE[tess] = list(langs)
    return langs


def _ocr_images_tesseract(paths: list[str], timeout_sec: float = 4.5) -> tuple[list[str | None], str]:
    tess = shutil.which("tesseract")
    if not tess or not paths:
        return [None for _ in paths], "none"
    deadline = time.monotonic() + max(0.5, float(timeout_sec))
    rem_lang = deadline - time.monotonic()
    if rem_lang <= 0.3:
        return [None for _ in paths], "none"
    installed_langs = _list_tesseract_languages(tess, timeout_sec=min(2.0, rem_lang))
    lang_candidates: list[list[str]] = []
    if installed_langs:
        lang_candidates.append(["-l", "+".join(installed_langs)])
    fallback_pair = ["-l", "chi_sim+eng"]
    if fallback_pair not in lang_candidates:
        lang_candidates.append(fallback_pair)
    lang_candidates.append([])

    out: list[str | None] = []
    used = False
    for p in paths:
        rem = deadline - time.monotonic()
        if rem <= 0.3:
            out.append(None)
            continue
        txt: str | None = None
        for lang_args in lang_candidates:
            try:
                proc = subprocess.run(
                    [tess, p, "stdout", *lang_args],
                    capture_output=True,
                    text=True,
                    timeout=min(2.5, rem),
                    check=False,
                )
                if proc.returncode == 0:
                    txt = proc.stdout or ""
                    used = True
                    break
            except (OSError, subprocess.SubprocessError):
                break
        out.append(txt)
    return out, ("tesseract" if used else "none")


def extract_image_ocr_text(
    image_paths: list[str] | None,
    *,
    timeout_sec: float | None = None,
) -> dict[str, Any]:
    """Run fast local OCR (macOS Apple Vision Accurate -> tesseract fallback) with stat-keyed cache."""
    if str(os.getenv("VEECO_DISABLE_LINE_OCR") or "").strip().lower() in ("1", "true", "yes"):
        return {"text": "", "engine": "disabled", "image_count": 0, "cached": False}
    valid_entries: list[tuple[str, tuple[str, int, int]]] = []
    for raw_p in (image_paths or []):
        s = str(raw_p or "").strip()
        if not s:
            continue
        try:
            p = Path(s)
            if not p.is_file():
                continue
            st_res = p.stat()
            if st_res.st_size <= 0 or st_res.st_size > 25 * 1024 * 1024:
                continue
            valid_entries.append((str(p), (str(p), int(st_res.st_mtime_ns), int(st_res.st_size))))
        except OSError:
            continue
    if not valid_entries:
        return {"text": "", "engine": "none", "image_count": 0, "cached": False}

    results_by_idx: dict[int, tuple[str, str]] = {}
    uncached_idxs: list[int] = []
    uncached_paths: list[str] = []
    with _PROFILE_LOCK:
        for idx, (path_str, ckey) in enumerate(valid_entries):
            hit = _OCR_CACHE.get(ckey)
            if hit is not None:
                results_by_idx[idx] = hit
            else:
                uncached_idxs.append(idx)
                uncached_paths.append(path_str)

    all_cached = len(uncached_paths) == 0
    if uncached_paths:
        eff_timeout = (
            float(timeout_sec)
            if timeout_sec is not None
            else min(15.0, 4.5 + 1.5 * max(0, len(uncached_paths) - 3))
        )
        ocr_deadline = time.monotonic() + max(0.5, eff_timeout)
        texts: list[str | None]
        texts, engine = _ocr_images_apple_vision(uncached_paths, timeout_sec=eff_timeout)
        if engine == "none":
            rem_ocr = ocr_deadline - time.monotonic()
            if rem_ocr > 0.5:
                texts, engine = _ocr_images_tesseract(uncached_paths, timeout_sec=rem_ocr)
        with _PROFILE_LOCK:
            if len(_OCR_CACHE) > 128:
                for old_k in list(_OCR_CACHE.keys())[:48]:
                    _OCR_CACHE.pop(old_k, None)
            for idx, raw_txt in zip(uncached_idxs, texts):
                if engine != "none" and raw_txt is not None:
                    cleaned = _clean_ocr_text(raw_txt, _MAX_OCR_CHARS_PER_IMG)
                    results_by_idx[idx] = (cleaned, engine)
                    _OCR_CACHE[valid_entries[idx][1]] = (cleaned, engine)
                else:
                    results_by_idx[idx] = ("", "none")

    combined_parts: list[str] = []
    engines: list[str] = []
    for idx in range(len(valid_entries)):
        txt, eng = results_by_idx.get(idx, ("", "none"))
        if eng and eng != "none" and eng not in engines:
            engines.append(eng)
        if txt:
            combined_parts.append(txt)
    if len(combined_parts) >= 2 and sum(len(p) for p in combined_parts) + len(combined_parts) - 1 > _MAX_OCR_CHARS_TOTAL:
        avail = max(0, _MAX_OCR_CHARS_TOTAL - (len(combined_parts) - 1))
        allocs = [0] * len(combined_parts)
        rem_budget = avail
        ordered_idxs = sorted(range(len(combined_parts)), key=lambda i: len(combined_parts[i]))
        for pos, pidx in enumerate(ordered_idxs):
            rem_count = len(combined_parts) - pos
            share = rem_budget // rem_count
            keep = min(len(combined_parts[pidx]), share)
            allocs[pidx] = keep
            rem_budget -= keep
        full_text = "\n".join(
            part[:allocs[i]].rstrip()
            for i, part in enumerate(combined_parts)
            if allocs[i] > 0 and part[:allocs[i]].rstrip()
        ).strip()
    else:
        full_text = "\n".join(combined_parts).strip()
    if len(full_text) > _MAX_OCR_CHARS_TOTAL:
        full_text = full_text[:_MAX_OCR_CHARS_TOTAL].rstrip()
    return {
        "text": full_text,
        "engine": engines[0] if engines else "none",
        "image_count": len(valid_entries),
        "cached": all_cached,
    }


def _probe_image_dimensions(raw: bytes) -> tuple[int, int] | None:
    """Fast header-only image dimension probe (PNG / JPEG / GIF / WebP) with zero subprocess cost."""
    n = len(raw)
    if n < 16:
        return None
    # PNG: 8-byte signature + IHDR length/type + width(4) + height(4)
    if raw[:8] == b"\x89PNG\r\n\x1a\n" and n >= 24 and raw[12:16] == b"IHDR":
        w, h = struct.unpack(">II", raw[16:24])
        return (w, h) if w > 0 and h > 0 else None
    # GIF
    if raw[:6] in (b"GIF87a", b"GIF89a") and n >= 10:
        w, h = struct.unpack("<HH", raw[6:10])
        return (w, h) if w > 0 and h > 0 else None
    # WebP
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP" and n >= 30:
        chunk = raw[12:16]
        if chunk == b"VP8X":
            w = 1 + int.from_bytes(raw[24:27], "little")
            h = 1 + int.from_bytes(raw[27:30], "little")
            return (w, h) if w > 0 and h > 0 else None
        if chunk == b"VP8 " and raw[23:26] == b"\x9d\x01\x2a":
            w, h = struct.unpack("<HH", raw[26:30])
            w &= 0x3FFF
            h &= 0x3FFF
            return (w, h) if w > 0 and h > 0 else None
        if chunk == b"VP8L" and raw[20] == 0x2F:
            bits = int.from_bytes(raw[21:25], "little")
            w = (bits & 0x3FFF) + 1
            h = ((bits >> 14) & 0x3FFF) + 1
            return (w, h) if w > 0 and h > 0 else None
    # JPEG: scan SOF markers
    if raw[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < n:
            if raw[i] != 0xFF:
                break
            while i < n and raw[i] == 0xFF:
                i += 1
            if i >= n:
                break
            marker = raw[i]
            i += 1
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                continue
            if i + 2 > n:
                break
            seg_len = struct.unpack(">H", raw[i : i + 2])[0]
            if seg_len < 2 or i + seg_len > n:
                break
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF) and seg_len >= 7:
                h, w = struct.unpack(">HH", raw[i + 3 : i + 7])
                return (w, h) if w > 0 and h > 0 else None
            i += seg_len
    return None


def _encode_image_raw_for_multimodal(
    image_path: str,
    max_bytes: int = 220_000,
    max_dim: int = 1280,
    *,
    cache_dir: Path | None = None,
    deadline: float | None = None,
) -> tuple[str, str] | None:
    """Encode a local image as `(mime, base64)`, downscaling large/HiDPI screenshots for fast routing."""
    try:
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("图片编码超时")
        p = Path(image_path)
        if not p.is_file():
            return None
        st = p.stat()
        cache_key = (str(p), int(st.st_mtime_ns), int(st.st_size), int(max_bytes), int(max_dim))
        with _PROFILE_LOCK:
            cached = _IMAGE_ENCODE_CACHE.get(cache_key)
            if cached is not None:
                return cached
        src_p = p
        used_cache_dir = cache_dir is not None
        if cache_dir is not None:
            prep_str = _prepare_image_path_for_cli(
                str(p),
                cache_dir,
                max_bytes=max_bytes,
                max_dim=max_dim,
                deadline=deadline,
            )
            prep_p = Path(prep_str)
            if prep_p.is_file():
                src_p = prep_p
        raw = src_p.read_bytes()
        if not raw:
            return None
        ext = src_p.suffix.lower()
        mime = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".gif": "image/gif",
        }.get(ext, "image/png")
        if not used_cache_dir:
            dims = _probe_image_dimensions(raw)
            oversize_dim = bool(dims and max(dims[0], dims[1]) > max_dim)
            if (len(raw) > max_bytes or oversize_dim) and sys.platform == "darwin" and shutil.which("sips"):
                sips_timeout = 3.0
                if deadline is not None:
                    rem_s = deadline - time.monotonic()
                    if rem_s <= 0:
                        raise TimeoutError("图片编码超时")
                    sips_timeout = min(3.0, rem_s)
                with tempfile.TemporaryDirectory(prefix="veeco-rt-img-") as td:
                    out_jpg = Path(td) / "thumb.jpg"
                    try:
                        proc = subprocess.run(
                            [
                                "sips",
                                "-Z",
                                str(max(320, int(max_dim))),
                                "-s",
                                "format",
                                "jpeg",
                                "-s",
                                "formatOptions",
                                "72",
                                str(p),
                                "--out",
                                str(out_jpg),
                            ],
                            capture_output=True,
                            timeout=sips_timeout,
                            check=False,
                        )
                    except subprocess.TimeoutExpired as exc:
                        if deadline is not None and time.monotonic() >= deadline:
                            raise TimeoutError("图片编码超时") from exc
                        proc = None
                    if proc is not None and proc.returncode == 0 and out_jpg.is_file():
                        thumb_bytes = out_jpg.read_bytes()
                        if thumb_bytes and (oversize_dim or len(thumb_bytes) < len(raw)):
                            raw = thumb_bytes
                            mime = "image/jpeg"
        if len(raw) > 4 * 1024 * 1024:
            return None
        encoded = (mime, base64.b64encode(raw).decode("ascii"))
        with _PROFILE_LOCK:
            if len(_IMAGE_ENCODE_CACHE) >= 64:
                _IMAGE_ENCODE_CACHE.clear()
            _IMAGE_ENCODE_CACHE[cache_key] = encoded
        return encoded
    except TimeoutError:
        raise
    except (OSError, subprocess.SubprocessError):
        return None


def _encode_image_for_vision(
    image_path: str,
    max_bytes: int = 220_000,
    max_dim: int = 1280,
    *,
    cache_dir: Path | None = None,
    deadline: float | None = None,
) -> str | None:
    """Encode a local image as a bounded base64 data URL (downscales large/HiDPI screenshots on macOS via sips)."""
    enc = _encode_image_raw_for_multimodal(
        image_path,
        max_bytes=max_bytes,
        max_dim=max_dim,
        cache_dir=cache_dir,
        deadline=deadline,
    )
    if not enc:
        return None
    mime, b64 = enc
    return f"data:{mime};base64,{b64}"


def prewarm_image_async(image_path: str | Path, store_root: Path | str | None = None) -> None:
    """Pre-compute OCR and resized CLI preview in background right after upload so chat send hits warm cache."""
    if os.getenv("APLIOT_DISABLE_UPLOAD_PREWARM") or os.getenv("APLIOT_AGENT_MODE", "").strip().lower() == "local":
        return
    clean_path = str(image_path or "").strip()
    if not clean_path:
        return

    def _run() -> None:
        try:
            extract_image_ocr_text([clean_path])
        except Exception:
            pass
        try:
            qa_cwd = (Path(store_root) / ".veeco_router_cwd") if store_root else (Path(tempfile.gettempdir()) / f"veeco-lqa-{os.getuid()}")
            qa_cwd.mkdir(mode=0o700, parents=True, exist_ok=True)
            _prepare_image_path_for_cli(clean_path, qa_cwd)
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True, name="veeco-upload-prewarm").start()


def _prepare_image_path_for_cli(
    image_path: str,
    cache_dir: Path,
    *,
    max_bytes: int = 220_000,
    max_dim: int = 1280,
    deadline: float | None = None,
) -> str:
    """Return a compact local image path for CLI multimodal routing (downscales Retina/large screenshots once)."""
    try:
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("图片预处理超时")
        p = Path(image_path)
        if not p.is_file():
            return image_path
        st = p.stat()
        with p.open("rb") as image:
            raw_head = image.read(max_bytes if st.st_size <= max_bytes else 65536)
        dims = _probe_image_dimensions(raw_head)
        oversize_dim = bool(dims and max(dims[0], dims[1]) > max_dim)
        if st.st_size <= max_bytes and not oversize_dim:
            return str(p)
        if sys.platform != "darwin" or not shutil.which("sips"):
            return str(p)
        img_cache_dir = cache_dir / ".img_cache"
        img_cache_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        sig = hashlib.sha256(f"{p}:{st.st_mtime_ns}:{st.st_size}:{max_dim}".encode("utf-8")).hexdigest()[:20]
        cached_jpg = img_cache_dir / f"{sig}.jpg"
        if cached_jpg.is_file() and cached_jpg.stat().st_size > 0:
            return str(cached_jpg)
        sips_timeout = 3.0
        if deadline is not None:
            rem_s = deadline - time.monotonic()
            if rem_s <= 0:
                raise TimeoutError("图片预处理超时")
            sips_timeout = min(3.0, rem_s)
        try:
            proc = subprocess.run(
                [
                    "sips",
                    "-Z",
                    str(max(320, int(max_dim))),
                    "-s",
                    "format",
                    "jpeg",
                    "-s",
                    "formatOptions",
                    "72",
                    str(p),
                    "--out",
                    str(cached_jpg),
                ],
                capture_output=True,
                timeout=sips_timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError("图片预处理超时") from exc
            return image_path
        if proc.returncode == 0 and cached_jpg.is_file() and cached_jpg.stat().st_size > 0:
            if oversize_dim or cached_jpg.stat().st_size < st.st_size:
                return str(cached_jpg)
            try:
                cached_jpg.unlink()
            except OSError:
                pass
    except TimeoutError:
        raise
    except (OSError, subprocess.SubprocessError):
        pass
    return image_path


_CLAUDE_EFFORT_REJECT_RE = re.compile(
    r"(?:unknown option|unrecognized option|unrecognized argument|unexpected argument|invalid option|unknown flag)",
    re.I,
)
_CLAUDE_STARTED_EVENT_TYPES = frozenset(
    {"system", "assistant", "result", "stream_event", "rate_limit_event", "error"}
)


def _build_claude_stream_json_input(
    text: str,
    image_paths: list[str],
    *,
    max_bytes: int = 220_000,
    max_dim: int = 1280,
    cache_dir: Path | None = None,
    deadline: float | None = None,
) -> tuple[str | None, int]:
    """Encode all images as a single Claude CLI `stream-json` user NDJSON line."""
    content_blocks: list[dict[str, Any]] = [{"type": "text", "text": text}]
    img_count = 0
    for ip in image_paths:
        enc = _encode_image_raw_for_multimodal(
            ip,
            max_bytes=max_bytes,
            max_dim=max_dim,
            cache_dir=cache_dir,
            deadline=deadline,
        )
        if enc:
            mime, b64 = enc
            content_blocks.append({
                "type": "image",
                "source": {"type": "base64", "media_type": mime, "data": b64},
            })
            img_count += 1
    if img_count <= 0:
        return None, 0
    ndjson_in = json.dumps(
        {"type": "user", "message": {"role": "user", "content": content_blocks}},
        ensure_ascii=False,
    ) + "\n"
    return ndjson_in, img_count


def _parse_claude_stream_json_text(stdout: str, *, require_result: bool = False) -> str:
    """Extract final assistant text from Claude CLI `stream-json` NDJSON output."""
    res_txt = ""
    asst_chunks: list[str] = []
    saw_valid_result = False
    for ln in str(stdout or "").splitlines():
        ln_s = ln.strip()
        if not ln_s:
            continue
        try:
            ev = json.loads(ln_s)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        ev_type = ev.get("type")
        if ev_type == "error":
            return ""
        if ev_type == "result":
            subtype = str(ev.get("subtype") or "").strip()
            if bool(ev.get("is_error")) or subtype not in ("", "success"):
                return ""
            saw_valid_result = True
            if ev.get("result"):
                res_txt = str(ev["result"])
        elif ev_type == "assistant" and isinstance(ev.get("message"), dict):
            for blk in (ev["message"].get("content") or []):
                if isinstance(blk, dict) and blk.get("type") == "text" and isinstance(blk.get("text"), str):
                    asst_chunks.append(blk["text"])
    if require_result and not saw_valid_result:
        return ""
    if res_txt.strip():
        return res_txt.strip()
    return "\n".join(asst_chunks).strip()


def _is_claude_effort_flag_rejected(stderr: str, stdout: str) -> bool:
    """Return True only when Claude CLI rejected `--effort` before starting any session event."""
    for ln in str(stdout or "").splitlines():
        ln_s = ln.strip()
        if not ln_s:
            continue
        try:
            ev = json.loads(ln_s)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("type") in _CLAUDE_STARTED_EVENT_TYPES:
            return False
    err_low = str(stderr or "").lower()
    return "effort" in err_low and bool(_CLAUDE_EFFORT_REJECT_RE.search(err_low))


def _build_project_catalog_for_llm(bundle: dict[str, Any]) -> list[dict[str, str]]:
    """Build a compact structured project context catalog (instructions, docs, goals, KB, recent tasks)."""
    line_ids: list[str] = bundle["line_ids"]
    line_names: dict[str, str] = bundle["line_names"]
    profiles: dict[str, dict[str, Any]] = bundle["profiles"]
    idf: dict[str, float] = bundle["idf"]
    catalog: list[dict[str, str]] = []
    for lid in line_ids:
        if lid == "personal":
            continue
        prof = profiles.get(lid) or {}
        rp = str(prof.get("root_path") or "").strip()
        repo_dir = Path(rp).name if rp else ""
        tf_map: dict[str, float] = prof.get("term_tf") or {}
        top_terms = sorted(
            ((t, float(v) * float(idf.get(t, 0.8))) for t, v in tf_map.items()),
            key=lambda x: -x[1],
        )
        keywords: list[str] = []
        for t, _ in top_terms:
            if any(t in prev or prev in t for prev in keywords):
                continue
            keywords.append(t)
            if len(keywords) >= 6:
                break
        goals_txt = " / ".join(str(x) for x in (prof.get("goal_titles") or [])[:3] if x)
        kb_txt = " / ".join(str(x) for x in (prof.get("knowledge_titles") or [])[:3] if x)
        recent_txt = " / ".join(str(x) for x in (prof.get("recent_tasks") or [])[:3] if x)
        habits_txt = " / ".join(str(x) for x in (prof.get("habit_hints") or [])[:3] if x)
        catalog.append({
            "id": lid,
            "name": line_names.get(lid, lid),
            "dir": repo_dir,
            "instructions": str(prof.get("instructions") or "").strip(),
            "doc_summary": str(prof.get("doc_summary") or "").strip(),
            "goals": _compact_snippet(goals_txt, 96) if goals_txt else "",
            "knowledge": _compact_snippet(kb_txt, 84) if kb_txt else "",
            "habits": _compact_snippet(habits_txt, 96) if habits_txt else "",
            "recent_tasks": _compact_snippet(recent_txt, 110) if recent_txt else "",
            "keywords": ", ".join(keywords),
        })
    return catalog[:16]


def _extract_json_dict(raw_text: str) -> dict[str, Any] | None:
    s = str(raw_text or "").strip()
    if not s:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", s, re.I)
    if fenced:
        s = fenced.group(1).strip()
    else:
        m = re.search(r"\{[\s\S]*\}", s)
        if m:
            s = m.group(0).strip()
    try:
        parsed = json.loads(s)
        return parsed if isinstance(parsed, dict) else None
    except ValueError:
        return None


def _api_lowest_effort(provider_cfg: dict | None) -> str:
    """Pick the lightest/lowest thinking level supported by the provider protocol."""
    proto = str((provider_cfg or {}).get("protocol") or "openai").strip().lower()
    if proto in ("anthropic", "gemini"):
        return "none"
    return "minimal"


def _rebase_cli_low_model(cli_id: str, model: str) -> str:
    """Map a selected CLI model variant (e.g. `gemini-4-neon-high` or `gemini-pro-orchestrator`) to its `-low` sibling for quick-lane routing."""
    clean = str(model or "").strip()
    if not clean or cli_id != "antigravity":
        return clean
    low_cf = clean.lower()
    if "orchestrator" in low_cf:
        if low_cf.endswith("-neon"):
            return "gemini-4-neon-low"
        return "gemini-4-carbon-low"
    for suf in _CLI_LOW_SUFFIXES:
        if clean.endswith(suf):
            return clean[: -len(suf)] + "-low"
    return clean


def _resolve_routing_engine(
    db,
    store_root: Path | str | None = None,
    *,
    agent: str = "",
    model_params: dict | None = None,
    provider_cfg: dict | None = None,
    _depth: int = 0,
) -> dict[str, Any] | None:
    """Resolve the exact lightweight routing engine strictly matching the user's currently selected engine.

    - Model API (`model:*`): strictly uses that exact provider & selected submodel at lowest thinking.
    - CLI (`codex` / `claude` / `antigravity` / `gemini` / `cli:*`): strictly uses that SAME CLI
      with tools disabled + lowest thinking level (never silently switches to another engine).
    - `route:<profile>` / `auto` / empty: resolves the active profile/default primary engine.
    """
    from . import agents as agents_mod
    from . import custom_agents, providers

    if isinstance(provider_cfg, dict):
        eff_model = str((model_params or {}).get("model") or provider_cfg.get("model") or "").strip()
        cfg_copy = {**provider_cfg, **({"model": eff_model} if eff_model else {})}
        return {
            "kind": "api",
            "agent": f"model:{cfg_copy.get('id') or 'custom'}",
            "model": eff_model or str(cfg_copy.get("model") or ""),
            "provider_cfg": cfg_copy,
            "store_root": str(store_root or ""),
            "supports_vision": providers.provider_supports_vision(cfg_copy, model_override=eff_model),
            "lowest_effort": _api_lowest_effort(cfg_copy),
        }

    if db is None:
        return None

    raw_agent = str(agent or "").strip()
    sel_model = str((model_params or {}).get("model") or "").strip()
    if raw_agent.lower() in ("local", "none"):
        return None

    if raw_agent.lower().startswith("route:") and _depth < 2:
        try:
            pol = providers.resolve_effective_routing_policy(db, agent_spec=raw_agent)
        except Exception:
            pol = {}
        for slot_key, mp_key in (
            ("thinking_model", "thinking_model_params"),
            ("planner", "planner_params"),
            ("executor", "executor_params"),
        ):
            cand_a = str(pol.get(slot_key) or "").strip()
            if cand_a and cand_a.lower() not in ("auto", "local", "none") and not cand_a.lower().startswith("route:"):
                slot_mp = pol.get(mp_key) if isinstance(pol.get(mp_key), dict) else model_params
                resolved = _resolve_routing_engine(
                    db,
                    store_root,
                    agent=cand_a,
                    model_params=slot_mp,
                    _depth=_depth + 1,
                )
                if resolved is not None:
                    return resolved
        raw_agent = "auto"

    if raw_agent.lower() in ("", "auto") and _depth < 2:
        try:
            def_eng = providers.resolve_default_engine(db, store_root)
            def_agent = str((def_eng or {}).get("agent") or "").strip()
            if def_agent and def_agent.lower() not in ("auto", "local", "none"):
                resolved = _resolve_routing_engine(
                    db,
                    store_root,
                    agent=def_agent,
                    model_params=model_params,
                    _depth=_depth + 1,
                )
                if resolved is not None:
                    return resolved
        except Exception:
            pass
        try:
            bg_prov = providers.resolve_background_provider(db, store_root)
            if isinstance(bg_prov, dict):
                return _resolve_routing_engine(
                    db,
                    store_root,
                    model_params=model_params,
                    provider_cfg=bg_prov,
                    _depth=_depth + 1,
                )
        except Exception:
            pass
        return None

    norm = providers.normalize_agent_spec(raw_agent)
    if not norm or norm in ("auto", "local", "none"):
        return None

    if norm.startswith("model:"):
        pid, sub_m = providers.parse_model_agent_id(norm)
        eff_model = sel_model or sub_m
        pref_id = f"{pid}:{eff_model}" if eff_model else pid
        prov = providers.resolve_active_provider(db, store_root, preferred_id=pref_id)
        if not isinstance(prov, dict) or not prov.get("ready"):
            return None
        final_model = str(prov.get("model") or eff_model or "").strip()
        return {
            "kind": "api",
            "agent": norm,
            "model": final_model,
            "provider_cfg": prov,
            "store_root": str(store_root or ""),
            "supports_vision": providers.provider_supports_vision(prov, model_override=final_model),
            "lowest_effort": _api_lowest_effort(prov),
        }

    if norm == "deepseek":
        prov = providers.resolve_active_provider(db, store_root, preferred_id="deepseek")
        if isinstance(prov, dict) and prov.get("ready"):
            eff_model = sel_model or str(prov.get("model") or "deepseek-chat").strip()
            cfg_copy = {**prov, "model": eff_model}
            return {
                "kind": "api",
                "agent": "deepseek",
                "model": eff_model,
                "provider_cfg": cfg_copy,
                "store_root": str(store_root or ""),
                "supports_vision": providers.provider_supports_vision(cfg_copy, model_override=eff_model),
                "lowest_effort": _api_lowest_effort(cfg_copy),
            }
        return None

    if norm in ("codex", "claude", "antigravity", "gemini"):
        if not providers.is_cli_agent_enabled(norm, db=db):
            return None
        env_bin_key = {
            "codex": "APLIOT_CODEX_BIN",
            "claude": "APLIOT_CLAUDE_BIN",
            "antigravity": "APLIOT_AGY_BIN",
            "gemini": "APLIOT_GEMINI_BIN",
        }[norm]
        default_exe = "agy" if norm == "antigravity" else norm
        raw_bin = (os.getenv(env_bin_key) or providers.cli_override_bin(norm, db=db) or default_exe).strip() or default_exe
        resolved_bin = agents_mod._resolve_binary(raw_bin) or shutil.which(raw_bin)
        if not resolved_bin:
            return None
        env_model_key = {
            "codex": "APLIOT_CODEX_MODEL",
            "claude": "APLIOT_CLAUDE_MODEL",
            "antigravity": "APLIOT_AGY_MODEL",
            "gemini": "APLIOT_GEMINI_MODEL",
        }[norm]
        eff_model = (sel_model or os.getenv(env_model_key) or providers.cli_agent_model(norm, db=db) or "").strip()
        return {
            "kind": "cli",
            "cli_id": norm,
            "agent": norm,
            "bin": str(resolved_bin),
            "model": eff_model,
            "store_root": str(store_root or ""),
            "supports_vision": norm in ("antigravity", "codex", "claude"),
            "lowest_effort": "low",
        }

    if norm.startswith("cli:"):
        try:
            c_list = custom_agents.list_custom_agents(db)
        except Exception:
            c_list = []
        ca = next((x for x in c_list if isinstance(x, dict) and str(x.get("id") or "") == norm), None)
        if not ca or not ca.get("enabled"):
            return None
        bin_p = str(ca.get("path") or "").strip() or shutil.which(str(ca.get("command") or "").strip())
        if not bin_p:
            return None
        return {
            "kind": "custom_cli",
            "cli_id": norm,
            "agent": norm,
            "bin": str(bin_p),
            "manifest": ca,
            "model": sel_model or str(ca.get("model") or "").strip(),
            "store_root": str(store_root or ""),
            "supports_vision": False,
            "lowest_effort": "low",
        }

    return None


def _build_routing_prompts(
    *,
    catalog: list[dict[str, str]],
    user_text: str,
    ocr_text: str,
    recent_thread: tuple[str, str] = ("", ""),
    line_names: dict[str, str] | None = None,
) -> tuple[str, str]:
    """Compose compact, context-rich system & user prompts for unified lightweight multimodal dispatch."""
    cat_blocks: list[str] = []
    for c in catalog:
        head = f"- id={c['id']} | name={c['name']}" + (f" | dir={c['dir']}" if c.get("dir") else "")
        details: list[str] = []
        if c.get("instructions"):
            details.append(f"说明:{c['instructions']}")
        if c.get("doc_summary"):
            details.append(f"文档:{c['doc_summary']}")
        if c.get("goals"):
            details.append(f"目标:{c['goals']}")
        if c.get("knowledge"):
            details.append(f"资料:{c['knowledge']}")
        if c.get("habits"):
            details.append(f"习惯:{c['habits']}")
        if c.get("recent_tasks"):
            details.append(f"近期:{c['recent_tasks']}")
        if c.get("keywords") and not (c.get("instructions") and c.get("doc_summary")):
            details.append(f"关键词:{c['keywords']}")
        if details:
            cat_blocks.append(head + "\n  " + " | ".join(details))
        else:
            cat_blocks.append(head)
    cat_lines = "\n".join(cat_blocks)

    sys_prompt = (
        "你是 Veeco 轻量多模态智能调度器。严禁调用任何工具、命令或读写文件，仅根据下方给定上下文与图文直接判别。\n"
        "请综合【已录入的项目上下文】与【用户输入（文字+截图）】判断（附带截图时，请直接观察界面布局、控件位置、高亮或红框等视觉标注，而非仅依赖 OCR 文字）：\n"
        "1) line：最匹配的项目 id；日常问答/通用事务选 \"personal\"；若图文信息仍无法明确归属，必须返回 \"uncertain\" 且 confidence<=0.45，禁止臆测。\n"
        "2) flow：\"quick\"(无图简短问答/寒暄/只读查进展/查状态/轻量信息查问)、\"ask\"(简单模型查询、业务数据/指标/接口只读核查、小型单轮试听或同输入模型对比)、\"build\"(改代码/修Bug/调样式/写脚本/构建排查)、\"research\"(多源调研/竞品对比/分析报告)、\"brief\"(一般方案讨论/撰写文稿/带图提问)。\n"
        "3) tier：\"L0\"(极速直出，含只读查进展/状态与简短问答)、\"L1\"(单体快跑)、\"L2\"(执行+独立验收)、\"L3\"(复杂多阶段编排)。\n"
        "4) domain：\"code\"(代码/调试/构建)、\"browser\"(浏览器/桌面GUI操作)、\"vision\"(纯视觉/截图识别)、\"analysis\"(方案/调研/长文)、\"quick\"(轻问答/查状态)。\n"
        f"5) title：仅依据当前用户输入，{task_titles.TITLE_INSTRUCTION}。\n"
        "只返回严格单行 JSON，禁止任何额外文字或 Markdown：\n"
        "{\"line\":\"<项目id|personal|uncertain>\",\"confidence\":0.0到1.0,\"reason\":\"不超过18字中文依据\",\"flow\":\"quick|ask|brief|build|research\",\"tier\":\"L0|L1|L2|L3\",\"domain\":\"code|browser|vision|analysis|quick\",\"flow_reason\":\"不超过14字中文依据\",\"title\":\"任务短标题\"}"
    )

    prompt_parts = [f"【已录入项目上下文】\n{cat_lines}"]
    th_line, th_title = recent_thread
    if th_line:
        th_name = (line_names or {}).get(th_line, th_line)
        th_hint = f"{th_name}({th_line})" + (f" · {th_title}" if th_title else "")
        prompt_parts.append(f"【同对话上一条弱参考（切勿盲从，跨项目截图务必以当前图文为准）】\n{th_hint}")
    prompt_parts.append(f"【用户输入】\n{user_text[:700] or '(仅附图片/无正文)'}")
    if ocr_text:
        prompt_parts.append(f"【截图 OCR 补充文字】\n{ocr_text[:900]}")
    user_prompt = "\n\n".join(prompt_parts)
    return sys_prompt, user_prompt


def _run_cli_line_routing(
    *,
    engine_spec: dict[str, Any],
    sys_prompt: str,
    user_prompt: str,
    image_paths: list[str],
    timeout_sec: float = 22.0,
    cli_runner_fn: Any = None,
) -> tuple[dict[str, Any] | None, str, str]:
    """Run lightweight no-tools + lowest-thinking multimodal routing on the user's currently selected CLI engine.

    Returns `(parsed_json, mode, effective_model)` where `mode` is `"vision"` or `"semantic"`.
    """
    cli_id = str(engine_spec.get("cli_id") or engine_spec.get("agent") or "").strip().lower()
    bin_path = str(engine_spec.get("bin") or "").strip()
    model = str(engine_spec.get("model") or "").strip()
    store_root_s = str(engine_spec.get("store_root") or "").strip()
    full_prompt = f"{sys_prompt}\n\n{user_prompt}"

    if cli_runner_fn is not None:
        try:
            res = cli_runner_fn({
                "cli_id": cli_id,
                "bin": bin_path,
                "model": model,
                "effort": "low",
                "no_tools": True,
                "sys_prompt": sys_prompt,
                "user_prompt": user_prompt,
                "prompt": full_prompt,
                "image_paths": list(image_paths),
            })
            if isinstance(res, dict):
                if "text" in res:
                    parsed = _extract_json_dict(str(res.get("text") or ""))
                    mode = str(res.get("mode") or ("vision" if image_paths and engine_spec.get("supports_vision") else "semantic"))
                    eff_m = str(res.get("model") or _rebase_cli_low_model(cli_id, model) or model)
                    return parsed, mode, eff_m
                return res, ("vision" if image_paths and engine_spec.get("supports_vision") else "semantic"), model
            if isinstance(res, str):
                return _extract_json_dict(res), ("vision" if image_paths and engine_spec.get("supports_vision") else "semantic"), model
        except Exception:
            return None, "", model
        return None, "", model

    if not bin_path:
        return None, "", model

    clean_env = {k: v for k, v in os.environ.items() if k != "DEEPSEEK_API_KEY"}
    has_imgs = bool(image_paths)
    deadline = time.monotonic() + max(4.0, float(timeout_sec))

    def _rem_timeout(min_sec: float = 3.0) -> float:
        rem = deadline - time.monotonic()
        return rem if rem >= min_sec else 0.0

    base_root = Path(store_root_s) if store_root_s else (Path(tempfile.gettempdir()) / f"veeco-rt-cli-{os.getuid()}")
    router_cwd = base_root / ".veeco_router_cwd"
    try:
        router_cwd.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        router_cwd = Path(tempfile.gettempdir())
    td = str(router_cwd)

    if True:
        if cli_id == "antigravity":
            from . import acp_client
            img_blocks: list[dict[str, Any]] = []
            try:
                for ip in image_paths:
                    enc = _encode_image_raw_for_multimodal(
                        ip,
                        max_bytes=160_000,
                        max_dim=960,
                        cache_dir=router_cwd,
                        deadline=deadline,
                    )
                    if enc:
                        mime, b64 = enc
                        img_blocks.append({"type": "image", "data": b64, "mimeType": mime})
            except TimeoutError:
                return None, "", _rebase_cli_low_model(cli_id, model) or model
            if acp_client.is_agy_acp_enabled():
                rem_acp = _rem_timeout(1.0)
                if rem_acp > 0:
                    try:
                        acp_res = acp_client.run_agy_acp_turn(
                            agy_bin=bin_path,
                            tid="",
                            prompt=full_prompt,
                            work_dir=td,
                            full_local=False,
                            env=clean_env,
                            model=_rebase_cli_low_model(cli_id, model) or model,
                            effort="low",
                            lane="quick",
                            prefer_fast_model=False,
                            no_tools=True,
                            image_blocks=img_blocks or None,
                            max_wall=rem_acp,
                        )
                        parsed = _extract_json_dict(str(acp_res.get("text") or ""))
                        eff_m = str(acp_res.get("model") or _rebase_cli_low_model(cli_id, model) or model)
                        if parsed is not None:
                            return parsed, ("vision" if img_blocks else "semantic"), eff_m
                    except Exception:
                        pass
            # CLI print fallback (text-only; skip if budget already exhausted)
            low_model = _rebase_cli_low_model(cli_id, model)
            rem_s = _rem_timeout(3.5)
            if rem_s <= 0:
                return None, "", low_model or model
            cmd = [bin_path, "--sandbox", "--disable-slash-commands", "--effort", "low", "--print-timeout", f"{int(max(4, rem_s))}s"]
            if low_model:
                cmd.extend(["--model", low_model])
            cmd.extend(["-p", full_prompt])
            try:
                proc = subprocess.run(cmd, cwd=td, env=clean_env, capture_output=True, text=True, timeout=rem_s, check=False)
                if proc.returncode == 0 and (proc.stdout or "").strip():
                    parsed = _extract_json_dict(proc.stdout)
                    if parsed is not None:
                        return parsed, "semantic", low_model or model
            except (OSError, subprocess.SubprocessError):
                pass
            return None, "", low_model or model

        if cli_id == "codex":
            from . import codex_client
            src_home = (os.getenv("CODEX_HOME") or "").strip() or str(Path.home() / ".codex")
            iso_home = codex_client.prepare_persistent_codex_home(
                base_root,
                src_codex_home=src_home,
                store_root="",
                line="router",
                exec_mode="sandbox",
                explicit_model=model,
                full_local=False,
                include_mcp=False,
                disable_tools=True,
                work_dir=td,
            )
            try:
                codex_imgs = (
                    [_prepare_image_path_for_cli(ip, router_cwd, deadline=deadline) for ip in image_paths]
                    if has_imgs
                    else []
                )
            except TimeoutError:
                return None, "", model
            if codex_client.is_enabled() and codex_client.supports_app_server(bin_path):
                rem_cdx = _rem_timeout(1.0)
                if rem_cdx > 0:
                    try:
                        c_res = codex_client.run_codex_app_server_turn(
                            codex_bin=bin_path,
                            tid="",
                            prompt=full_prompt,
                            work_dir=td,
                            full_local=False,
                            env={**clean_env, "CODEX_HOME": iso_home},
                            codex_home=iso_home,
                            model=model,
                            effort="low",
                            image_paths=codex_imgs or None,
                            prefer_quick=True,
                            max_wall=rem_cdx,
                        )
                        parsed = _extract_json_dict(str(c_res.get("text") or ""))
                        eff_m = str(c_res.get("model") or model)
                        if parsed is not None:
                            return parsed, ("vision" if has_imgs else "semantic"), eff_m
                    except Exception:
                        pass
            # Direct `codex exec` fallback (only when remaining budget suffices)
            rem_s = _rem_timeout(3.5)
            if rem_s <= 0:
                return None, "", model
            with tempfile.TemporaryDirectory(prefix="veeco-rt-cdx-out-", ignore_cleanup_errors=True) as out_td:
                out_file = Path(out_td) / "route_out.txt"
                cmd = [
                    bin_path, "exec",
                    "--ignore-user-config", "--ignore-rules", "--ephemeral",
                    "--skip-git-repo-check",
                    "--sandbox", "read-only",
                    "--disable", "shell_tool",
                    "-c", 'model_reasoning_effort="low"',
                ]
                if model:
                    cmd.extend(["-m", model])
                for ip in codex_imgs:
                    cmd.extend(["-i", ip])
                cmd.extend(["-o", str(out_file), "-"])
                try:
                    proc = subprocess.run(
                        cmd,
                        input=full_prompt,
                        cwd=td,
                        env={**clean_env, "CODEX_HOME": iso_home},
                        capture_output=True,
                        text=True,
                        timeout=rem_s,
                        check=False,
                    )
                    raw_out = out_file.read_text(encoding="utf-8", errors="ignore").strip() if out_file.is_file() else ""
                    if not raw_out:
                        raw_out = (proc.stdout or "").strip()
                    if proc.returncode == 0 and raw_out:
                        parsed = _extract_json_dict(raw_out)
                        if parsed is not None:
                            return parsed, ("vision" if has_imgs else "semantic"), model
                except (OSError, subprocess.SubprocessError):
                    pass
            return None, "", model

        if cli_id == "claude":
            base_flags_no_effort = [
                "--tools", "",
                "--no-session-persistence",
                "--disable-slash-commands",
                "--strict-mcp-config",
                "--mcp-config", '{"mcpServers":{}}',
                "--system-prompt", sys_prompt,
            ]
            if model:
                base_flags_no_effort.extend(["--model", model])
            base_flags = ["--effort", "low", *base_flags_no_effort]
            # 1. Native multimodal via stream-json when images attached
            if has_imgs:
                try:
                    ndjson_in, img_count = _build_claude_stream_json_input(
                        user_prompt,
                        list(image_paths),
                        cache_dir=router_cwd,
                        deadline=deadline,
                    )
                except TimeoutError:
                    return None, "", model
                if ndjson_in and img_count > 0:
                    for flags in (base_flags, base_flags_no_effort):
                        rem_v = _rem_timeout(1.0)
                        if rem_v <= 0:
                            break
                        cmd = [
                            bin_path, "-p",
                            "--input-format", "stream-json",
                            "--output-format", "stream-json",
                            "--verbose",
                            *flags,
                        ]
                        try:
                            proc = subprocess.run(
                                cmd,
                                input=ndjson_in,
                                cwd=td,
                                env=clean_env,
                                capture_output=True,
                                text=True,
                                timeout=rem_v,
                                check=False,
                            )
                            if proc.returncode == 0 and (proc.stdout or "").strip():
                                res_txt = _parse_claude_stream_json_text(proc.stdout, require_result=False)
                                parsed = _extract_json_dict(res_txt)
                                if parsed is not None:
                                    return parsed, "vision", model
                                break
                            if flags is base_flags and not _is_claude_effort_flag_rejected(
                                proc.stderr or "", proc.stdout or ""
                            ):
                                break
                        except (OSError, subprocess.SubprocessError):
                            break
            # 2. Fast text-only `-p` with zero tools + custom compact system prompt + low effort
            for flags in (base_flags, base_flags_no_effort):
                rem_s = _rem_timeout(3.0)
                if rem_s <= 0:
                    return None, "", model
                cmd = [bin_path, "-p", "--output-format", "text", *flags]
                try:
                    proc = subprocess.run(
                        cmd,
                        input=user_prompt,
                        cwd=td,
                        env=clean_env,
                        capture_output=True,
                        text=True,
                        timeout=rem_s,
                        check=False,
                    )
                    if proc.returncode == 0 and (proc.stdout or "").strip():
                        parsed = _extract_json_dict(proc.stdout)
                        if parsed is not None:
                            return parsed, "semantic", model
                        break
                    err_s = f"{proc.stderr or ''}\n{proc.stdout or ''}".lower()
                    if flags is base_flags and "effort" not in err_s:
                        break
                except (OSError, subprocess.SubprocessError):
                    break
            return None, "", model

        if cli_id == "gemini":
            cmd = [bin_path, "-p", full_prompt]
            if model:
                cmd.extend(["-m", model])
            try:
                proc = subprocess.run(cmd, cwd=td, env=clean_env, capture_output=True, text=True, timeout=timeout_sec, check=False)
                if proc.returncode == 0 and (proc.stdout or "").strip():
                    parsed = _extract_json_dict(proc.stdout)
                    if parsed is not None:
                        return parsed, "semantic", model
            except (OSError, subprocess.SubprocessError):
                pass
            return None, "", model

        if engine_spec.get("kind") == "custom_cli":
            cmd = [bin_path, "-p", full_prompt]
            try:
                proc = subprocess.run(cmd, cwd=td, env=clean_env, capture_output=True, text=True, timeout=timeout_sec, check=False)
                if proc.returncode == 0 and (proc.stdout or "").strip():
                    parsed = _extract_json_dict(proc.stdout)
                    if parsed is not None:
                        return parsed, "semantic", model
            except (OSError, subprocess.SubprocessError):
                pass
            return None, "", model

    return None, "", model


def _project_vote(signal: dict, line_names: dict[str, str]) -> tuple[str, float]:
    """Accept only a known ID or a unique name and a finite probability."""
    target = str(signal.get("line") or "").strip()
    if target not in line_names and target != "uncertain":
        key = target.casefold()
        matches = [lid for lid, name in line_names.items() if key in (lid.casefold(), name.casefold())]
        if not matches and key in ("个人工作", "个人", "personal") and "personal" in line_names:
            matches = ["personal"]
        target = matches[0] if len(matches) == 1 else "uncertain"
    confidence = signal.get("confidence")
    try:
        value = float(confidence) if not isinstance(confidence, bool) else 0.0
    except (ValueError, TypeError, OverflowError):
        value = 0.0
    return target, value if 0.0 <= value <= 1.0 else 0.0


def _run_llm_line_routing(
    *,
    user_text: str,
    ocr_text: str,
    image_paths: list[str],
    catalog: list[dict[str, str]],
    valid_line_ids: set[str],
    provider_cfg: dict | None = None,
    engine_spec: dict[str, Any] | None = None,
    recent_thread: tuple[str, str] = ("", ""),
    line_names: dict[str, str] | None = None,
    chat_fn: Any = None,
    cli_runner_fn: Any = None,
) -> dict[str, Any] | None:
    """Lightweight multimodal/semantic routing using the user's currently selected engine at lowest thinking.

    Supports both API providers (`model:*`) and CLI engines (`codex` / `claude` / `antigravity` / `gemini` / `cli:*`)
    with tools strictly disabled and lowest thinking level enforced.
    Runs ONLY outside DB transactions and returns None gracefully on any error.
    """
    if not catalog:
        return None
    if engine_spec is None and provider_cfg is None and chat_fn is None and cli_runner_fn is None:
        return None
    if chat_fn is None and cli_runner_fn is None:
        if str(os.getenv("APLIOT_AGENT_MODE") or "auto").strip().lower() == "local":
            return None
        if str(os.getenv("VEECO_DISABLE_LINE_LLM") or "").strip().lower() in ("1", "true", "yes"):
            return None

    from . import providers

    eff_engine: dict[str, Any]
    if isinstance(engine_spec, dict):
        eff_engine = engine_spec
    else:
        p_cfg = provider_cfg if isinstance(provider_cfg, dict) else {}
        eff_engine = {
            "kind": "api",
            "agent": f"model:{p_cfg.get('id') or 'custom'}",
            "model": str(p_cfg.get("model") or "router-model").strip(),
            "provider_cfg": p_cfg,
            "supports_vision": providers.provider_supports_vision(p_cfg) if p_cfg else False,
            "lowest_effort": _api_lowest_effort(p_cfg),
        }

    eng_kind = str(eff_engine.get("kind") or "api")
    eng_agent = str(eff_engine.get("agent") or "custom").strip()
    model_name = str(eff_engine.get("model") or "").strip()
    lowest_effort = str(eff_engine.get("lowest_effort") or "low").strip()
    supports_vision = bool(image_paths and eff_engine.get("supports_vision"))

    # Check short-TTL in-memory cache
    img_sig = []
    for p in (image_paths or []):
        try:
            st_r = Path(p).stat()
            img_sig.append((p, int(st_r.st_mtime_ns), int(st_r.st_size)))
        except OSError:
            continue
    cache_raw = json.dumps(
        {
            "kind": eng_kind,
            "agent": eng_agent,
            "model": model_name,
            "eff": lowest_effort,
            "vis": supports_vision,
            "txt": user_text[:500],
            "ocr": ocr_text[:800],
            "imgs": img_sig,
            "th": recent_thread[0] if recent_thread else "",
            "cat": [(c["id"], c.get("instructions", "")[:60], c.get("doc_summary", "")[:60], c.get("habits", "")[:48]) for c in catalog],
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    cache_key = hashlib.sha256(cache_raw.encode("utf-8")).hexdigest()[:24]
    now_t = time.monotonic()
    with _PROFILE_LOCK:
        cached = _LLM_ROUTE_CACHE.get(cache_key)
        if cached and (now_t - cached[0]) < _LLM_ROUTE_CACHE_TTL_SEC:
            return dict(cached[1])

    sys_prompt, user_prompt = _build_routing_prompts(
        catalog=catalog,
        user_text=user_text,
        ocr_text=ocr_text,
        recent_thread=recent_thread,
        line_names=line_names,
    )

    t0 = time.monotonic()
    parsed: dict[str, Any] | None = None
    used_mode = ""
    effective_model = model_name

    if eng_kind in ("cli", "custom_cli") or cli_runner_fn is not None:
        try:
            parsed, used_mode, effective_model = _run_cli_line_routing(
                engine_spec=eff_engine,
                sys_prompt=sys_prompt,
                user_prompt=user_prompt,
                image_paths=list(image_paths or []),
                timeout_sec=min(40.0, 22.0 + 2.0 * max(0, len(image_paths or []) - 2)),
                cli_runner_fn=cli_runner_fn,
            )
        except Exception:
            parsed, used_mode, effective_model = None, "", model_name
    else:
        api_cfg = eff_engine.get("provider_cfg") if isinstance(eff_engine.get("provider_cfg"), dict) else provider_cfg
        api_model = model_name or str((api_cfg or {}).get("model") or "router-model").strip()
        effective_model = api_model

        def _invoke_api(payload: dict, timeout_s: int) -> dict | None:
            try:
                if chat_fn is not None:
                    resp = chat_fn(payload)
                else:
                    resp = providers.call_provider_chat(api_cfg, payload, timeout=timeout_s, hard_timeout=True)
                choices = resp.get("choices") if isinstance(resp, dict) else None
                if isinstance(choices, list) and choices:
                    msg = choices[0].get("message") if isinstance(choices[0], dict) else None
                    content = str((msg or {}).get("content") or "").strip()
                    return _extract_json_dict(content)
            except Exception:
                return None
            return None

        base_low_thinking = {
            "model": api_model,
            "temperature": 0.0,
            "max_tokens": 220,
            "_effort": lowest_effort,
            "_thinking_budget": 0,
        }

        # 1. Try native Vision API first when selected model supports image inputs
        if supports_vision and image_paths:
            vis_budget = min(20.0, 8.0 + 2.0 * max(0, len(image_paths) - 2))
            vis_deadline = time.monotonic() + vis_budget
            store_root_s = str(eff_engine.get("store_root") or "").strip()
            api_cache_dir: Path | None = None
            if store_root_s:
                api_cache_dir = Path(store_root_s) / ".veeco_router_cwd"
                try:
                    api_cache_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
                except OSError:
                    api_cache_dir = None
            img_blocks: list[dict[str, Any]] = []
            try:
                for ip in image_paths:
                    data_url = _encode_image_for_vision(ip, cache_dir=api_cache_dir, deadline=vis_deadline)
                    if data_url:
                        img_blocks.append({"type": "image_url", "image_url": {"url": data_url}})
            except TimeoutError:
                img_blocks = []
            if img_blocks:
                rem_api = vis_deadline - time.monotonic()
                if rem_api >= 1.0:
                    vis_payload = {
                        **base_low_thinking,
                        "messages": [
                            {"role": "system", "content": sys_prompt},
                            {"role": "user", "content": [{"type": "text", "text": user_prompt}, *img_blocks]},
                        ],
                    }
                    parsed = _invoke_api(vis_payload, timeout_s=max(1, int(rem_api)))
                    if parsed is not None:
                        used_mode = "vision"

        # 2. Fallback to text-only semantic API (using user text + OCR text)
        if parsed is None and (user_text.strip() or ocr_text.strip()):
            txt_payload = {
                **base_low_thinking,
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            parsed = _invoke_api(txt_payload, timeout_s=6)
            if parsed is not None:
                used_mode = "semantic"

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    if not parsed:
        return None

    names = line_names or {c["id"]: c["name"] for c in catalog}
    raw_line, conf = _project_vote(parsed, {lid: names.get(lid, lid) for lid in valid_line_ids})
    reason = str(parsed.get("reason") or "").strip()[:48]

    raw_flow = str(parsed.get("flow") or "").strip().lower()
    norm_flow = _FLOW_SYNONYMS.get(raw_flow, raw_flow)
    suggested_flow = norm_flow if norm_flow in _VALID_SUGGESTED_FLOWS else ""
    raw_tier = str(parsed.get("tier") or "").strip().upper()
    suggested_tier = raw_tier if raw_tier in _VALID_SUGGESTED_TIERS else ""
    if suggested_flow == "ask" and not suggested_tier:
        suggested_tier = "L1"
    raw_dom = str(parsed.get("domain") or "").strip().lower()
    norm_dom = _DOMAIN_SYNONYMS.get(raw_dom, raw_dom)
    if norm_dom in _VALID_SUGGESTED_DOMAINS:
        suggested_domain = norm_dom
    elif suggested_flow == "build":
        suggested_domain = "code"
    elif suggested_flow in ("quick", "ask"):
        suggested_domain = "quick"
    elif suggested_flow == "research":
        suggested_domain = "analysis"
    else:
        suggested_domain = ""
    flow_reason = str(parsed.get("flow_reason") or "").strip()[:40]

    out = {
        "mode": used_mode or "semantic",
        "line": raw_line,
        "confidence": conf,
        "reason": reason,
        "suggested_title": task_titles.model_title(parsed.get("title")),
        "suggested_flow": suggested_flow,
        "suggested_tier": suggested_tier,
        "suggested_domain": suggested_domain,
        "flow_reason": flow_reason,
        "router_engine": eng_agent,
        "router_model": effective_model,
        "router_effort": lowest_effort,
        "router_ms": elapsed_ms,
    }
    with _PROFILE_LOCK:
        if len(_LLM_ROUTE_CACHE) > 64:
            for old_k in list(_LLM_ROUTE_CACHE.keys())[:24]:
                _LLM_ROUTE_CACHE.pop(old_k, None)
        _LLM_ROUTE_CACHE[cache_key] = (now_t, dict(out))
    return out


def _score_bundle_and_decide(
    *,
    bundle: dict[str, Any],
    text: str,
    title: str = "",
    explicit_line: str = "",
    line_locked: bool = False,
    focused_line: str = "",
    ctx_paths: list[str] | None = None,
    has_attachments: bool = False,
    attachment_names: list[str] | None = None,
    image_paths: list[str] | None = None,
    ocr_text: str | None = None,
    vision_signal: dict | None = None,
    allow_ocr: bool = True,
    project_only: bool = False,
    allow_llm: bool = False,
    provider_cfg: dict | None = None,
    engine_spec: dict[str, Any] | None = None,
    chat_fn: Any = None,
    cli_runner_fn: Any = None,
    recent_thread: tuple[str, str] = ("", ""),
    recent_active: tuple[str, str] = ("", ""),
    excluded_lines: set[str] | list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Pure in-memory + optional multimodal model/OCR routing scorer (requires zero active DB locks)."""
    line_ids: list[str] = bundle["line_ids"]
    line_names: dict[str, str] = bundle["line_names"]
    profiles: dict[str, dict[str, Any]] = bundle["profiles"]
    segment_owners: dict[str, set[str]] = bundle["segment_owners"]
    basename_owners: dict[str, set[str]] = bundle["basename_owners"]
    idf: dict[str, float] = bundle["idf"]
    habits: list[dict[str, Any]] = bundle["habits"]
    corrections: dict[str, Any] = bundle["corrections"]
    excl_set = {str(x).strip() for x in (excluded_lines or ()) if str(x or "").strip() and str(x).strip() != "personal"}

    clean_exp = str(explicit_line or "").strip()
    if clean_exp and clean_exp in line_names and line_locked:
        return {
            "line": clean_exp,
            "line_name": line_names[clean_exp],
            "confidence": 1.0,
            "level": "explicit",
            "auto_assigned": False,
            "matched_specifically": True,
            "needs_confirmation": False,
            "auto_confirm_sec": 0,
            "default_line": clean_exp,
            "default_line_name": line_names[clean_exp],
            "confirm_reason": "",
            "ocr_used": False,
            "ocr_engine": "none",
            "ocr_snippet": "",
            "vision_used": False,
            "semantic_used": False,
            "dispatch_mode": "explicit",
            "suggested_flow": "",
            "suggested_tier": "",
            "suggested_domain": "",
            "flow_reason": "",
            "router_engine": "",
            "router_model": "",
            "router_effort": "",
            "router_ms": 0,
            "reason": f"已按当前选定工作线「{line_names[clean_exp]}」派发",
            "signals": [{"kind": "explicit", "label": f"已选定工作线 {line_names[clean_exp]}", "score": 12.0}],
            "candidates": [{
                "line": clean_exp,
                "line_name": line_names[clean_exp],
                "score": 12.0,
                "confidence": 1.0,
                "reason": "当前已选定工作线",
                "is_default": True,
            }],
        }

    att_text = " ".join(str(x or "").strip() for x in (attachment_names or []) if str(x or "").strip())
    if project_only and image_paths:
        # A renamed upload must not short-circuit recognition of the actual screen.
        att_text = ""
    combined = "\n".join(x for x in (str(title or "").strip(), str(text or "").strip(), att_text) if x).strip()
    text_low = combined.lower()
    query_terms = list(dict.fromkeys(extract_terms(combined)))

    mentioned_paths: list[str] = []
    for cp in (ctx_paths or []):
        s = str(cp or "").strip()
        if s:
            mentioned_paths.append(s)
    for m in _ABS_PATH_RE.finditer(combined):
        mentioned_paths.append(m.group(1).strip())
    mentioned_files = [m.group(1).strip().lower() for m in _FILE_REF_RE.finditer(combined)]

    scores: dict[str, float] = {lid: 0.0 for lid in line_ids}
    evidences: dict[str, list[dict[str, Any]]] = {lid: [] for lid in line_ids}
    direct_hit_lines: set[str] = set()
    ambiguous_names: set[str] = set()

    def _add_signal(lid: str, kind: str, label: str, pts: float) -> None:
        if lid not in scores or pts <= 0 or lid in excl_set:
            return
        scores[lid] += pts
        evidences[lid].append({"kind": kind, "label": label, "score": round(pts, 2)})

    def _score_lexical_source(src_text: str, *, is_ocr: bool = False) -> None:
        src_clean = str(src_text or "").strip()
        if not src_clean:
            return
        src_low = src_clean.lower()
        src_terms = list(dict.fromkeys(extract_terms(src_clean)))
        prefix = "图中文字" if is_ocr else ""
        src_direct: set[str] = set()

        # 1. Exact project name or ID match (longest-first with span claiming so e.g.
        #    "veeco-operations" never triggers a spurious "veeco" prefix collision)
        exact_candidates: list[tuple[int, str, str, list[tuple[int, int]]]] = []
        token_owners: dict[str, set[str]] = {}
        for lid in line_ids:
            if is_ocr and lid == "personal":
                continue
            lname = line_names[lid]
            for tok in (lname, lid):
                t = tok.strip()
                if len(t) >= 2:
                    spans = _find_token_spans(t, src_low)
                    if spans:
                        exact_candidates.append((len(t), t, lid, spans))
                        token_owners.setdefault(t.casefold(), set()).add(lid)
        exact_candidates.sort(key=lambda item: (-item[0], item[2]))
        claimed_name_spans: list[tuple[int, int]] = []
        step1_hit_lines: set[str] = set()
        for _, best_tok, lid, spans in exact_candidates:
            if lid in step1_hit_lines:
                continue
            unclaimed = [
                (s, e) for (s, e) in spans
                if not any(cs <= s and e <= ce for cs, ce in claimed_name_spans)
            ]
            if not unclaimed:
                continue
            claimed_name_spans.extend(unclaimed)
            # SQLite permits case-distinct names. A shared spelling is not an
            # exact project hit, regardless of the order of the project IDs.
            owners = token_owners[best_tok.casefold()]
            if len(owners) > 1:
                non_excl_owners = owners - excl_set
                if len(non_excl_owners) > 1:
                    ambiguous_names.update(non_excl_owners)
                    for owner in non_excl_owners:
                        _add_signal(owner, "ambiguous_name", f"{prefix}项目名存在重名", 1.0)
                continue
            step1_hit_lines.add(lid)
            if lid in excl_set:
                continue
            if is_ocr and lid in direct_hit_lines:
                continue
            pts = (11.5 if is_ocr else 12.0) + min(2.0, len(best_tok) * 0.08)
            lbl = f"{prefix}命中项目名「{best_tok}」" if is_ocr else f"提及项目名「{best_tok}」"
            _add_signal(lid, "ocr_name" if is_ocr else "explicit_name", lbl, pts)
            direct_hit_lines.add(lid)
            src_direct.add(lid)

        # 2. Alias / name-segment / repo-dir-basename match (skip spans already claimed by full names)
        for seg, owners in segment_owners.items():
            seg_spans = _find_token_spans(seg, src_low)
            if not seg_spans:
                continue
            unclaimed_seg = [
                (s, e) for (s, e) in seg_spans
                if not any(cs <= s and e <= ce for cs, ce in claimed_name_spans)
            ]
            if not unclaimed_seg:
                continue
            if len(owners) == 1:
                lid = next(iter(owners))
                if lid not in direct_hit_lines and lid not in excl_set:
                    lbl = f"{prefix}命中项目标识 `{seg}`" if is_ocr else f"命中项目标识 `{seg}`"
                    _add_signal(lid, "ocr_alias" if is_ocr else "alias_segment", lbl, 8.2 if is_ocr else 8.6)
                    direct_hit_lines.add(lid)
                    src_direct.add(lid)
            elif len(owners) <= 3:
                for lid in owners:
                    if lid not in direct_hit_lines and lid not in src_direct and lid not in excl_set:
                        lbl = f"{prefix}命中前缀标识 `{seg}`" if is_ocr else f"命中前缀标识 `{seg}`"
                        _add_signal(lid, "ocr_alias" if is_ocr else "shared_segment", lbl, 3.6 if is_ocr else 2.8)

        # 3. Repo file match (and path match for user text)
        if not is_ocr:
            for raw_p in mentioned_paths:
                try:
                    resolved_p = Path(raw_p).expanduser().resolve()
                except (OSError, RuntimeError, ValueError):
                    continue
                for lid, prof in profiles.items():
                    rp = prof["root_path"]
                    if not rp or lid in excl_set:
                        continue
                    try:
                        root_obj = Path(rp).resolve()
                        if resolved_p == root_obj or resolved_p.is_relative_to(root_obj):
                            _add_signal(lid, "path_match", f"命中项目目录 `{root_obj.name}`", 11.0)
                            direct_hit_lines.add(lid)
                    except (OSError, RuntimeError, ValueError):
                        continue

        src_files = [m.group(1).strip().lower() for m in _FILE_REF_RE.finditer(src_clean)] if is_ocr else mentioned_files
        for fref in src_files:
            clean_f = fref.lstrip("./")
            base_f = clean_f.rsplit("/", 1)[-1]
            matched_rel = False
            for lid, prof in profiles.items():
                if not prof["root_path"] or lid in excl_set:
                    continue
                if "/" in clean_f and (clean_f in prof["rel_files"] or (Path(prof["root_path"]) / clean_f).exists()):
                    lbl = f"{prefix}命中仓库文件 `{clean_f}`" if is_ocr else f"命中仓库文件 `{clean_f}`"
                    _add_signal(lid, "ocr_file" if is_ocr else "file_match", lbl, 8.8 if is_ocr else 9.5)
                    direct_hit_lines.add(lid)
                    matched_rel = True
            if not matched_rel and base_f not in _GENERIC_FILENAMES:
                owners = basename_owners.get(base_f) or set()
                if len(owners) == 1:
                    lid = next(iter(owners))
                    if lid not in excl_set:
                        lbl = f"{prefix}命中仓库文件 `{base_f}`" if is_ocr else f"命中仓库文件 `{base_f}`"
                        _add_signal(lid, "ocr_file" if is_ocr else "file_match", lbl, 6.2 if is_ocr else 6.5)
                        direct_hit_lines.add(lid)
                elif 1 < len(owners) <= 3:
                    for lid in owners:
                        if lid not in excl_set:
                            lbl = f"{prefix}匹配文件 `{base_f}`" if is_ocr else f"匹配文件 `{base_f}`"
                            _add_signal(lid, "ocr_file" if is_ocr else "file_match", lbl, 1.8 if is_ocr else 2.0)

        # 4. Line-scoped routing habits & learned corrections
        for h in habits:
            hit_kws = [kw for kw in h["keywords"] if _match_token_in_text(kw, src_low)]
            if hit_kws and h["line"] not in src_direct and h["line"] not in excl_set:
                lbl = f"{prefix}命中工作习惯「{h['title'] or hit_kws[0]}」" if is_ocr else f"命中工作习惯「{h['title'] or hit_kws[0]}」"
                _add_signal(h["line"], "ocr_habit" if is_ocr else "habit_match", lbl, 5.2 if is_ocr else 5.5)
                direct_hit_lines.add(h["line"])

        tw = corrections.get("token_weights") if isinstance(corrections, dict) else {}
        if isinstance(tw, dict) and src_terms:
            corr_hits: dict[str, list[tuple[str, float]]] = {}
            for qt in src_terms:
                bucket = tw.get(qt)
                if isinstance(bucket, dict):
                    for lid, w in bucket.items():
                        if lid in scores and float(w or 0) > 0:
                            corr_hits.setdefault(lid, []).append((qt, float(w)))
            for lid, items in corr_hits.items():
                items.sort(key=lambda x: -x[1])
                pts = min(5.4 if not is_ocr else 4.2, sum(w for _, w in items[:4]) * (1.1 if not is_ocr else 0.9))
                top_terms = "、".join(t for t, _ in items[:3])
                if pts >= 1.2:
                    lbl = f"{prefix}复用历史改派偏好「{top_terms}」" if is_ocr else f"复用历史改派偏好「{top_terms}」"
                    _add_signal(lid, "learned_correction", lbl, pts)

        # 5. Dynamic project profile lexical affinity (BM25 / IDF)
        if src_terms:
            for lid, prof in profiles.items():
                if lid == "personal":
                    continue
                tf_map = prof["term_tf"]
                if not tf_map:
                    continue
                matched_terms: list[tuple[str, float, float]] = []
                min_contrib = 0.50 if is_ocr else 0.35
                for qt in src_terms:
                    tf_val = tf_map.get(qt)
                    if not tf_val:
                        continue
                    idf_val = idf.get(qt, 0.8)
                    contrib = tf_val * idf_val
                    if contrib >= min_contrib:
                        matched_terms.append((qt, contrib, idf_val))
                if not matched_terms:
                    continue
                matched_terms.sort(key=lambda x: -x[1])
                top_matched = matched_terms[:6]
                raw_sum = sum(c for _, c, _ in top_matched)
                distinct_cnt = len(top_matched)
                max_idf = max(iv for _, _, iv in top_matched)
                if distinct_cnt >= 2 or (max_idf >= 1.25 and raw_sum >= 0.9):
                    pts = min(6.0 if is_ocr else 6.5, raw_sum * (1.25 if is_ocr else 1.65))
                    if pts >= 1.45:
                        display_terms: list[str] = []
                        for term, _, _ in sorted(top_matched, key=lambda x: (-len(x[0]), -x[1])):
                            if any(term in prev or prev in term for prev in display_terms):
                                continue
                            display_terms.append(term)
                            if len(display_terms) >= 3:
                                break
                        lbl = f"{prefix}命中项目特征「{'、'.join(display_terms)}」" if is_ocr else f"命中项目特征「{'、'.join(display_terms)}」"
                        _add_signal(lid, "ocr_profile" if is_ocr else "profile_terms", lbl, pts)

    # Phase A: User text + filenames + ctx_paths
    _score_lexical_source(combined, is_ocr=False)

    # Zero-latency short-circuit for pure trivial greetings/pings with no attachments or project hits
    stripped_greeting = re.sub(r"[\s!！?？。.,，~～]+", "", combined)
    if (
        not project_only and stripped_greeting
        and len(stripped_greeting) <= 16
        and _TRIVIAL_QUICK_RE.match(stripped_greeting)
        and not has_attachments
        and not image_paths
        and not mentioned_paths
        and not mentioned_files
        and not any(scores.values())
    ):
        fb_id, fb_name = _default_fallback_line(line_ids, line_names)
        return {
            "line": fb_id,
            "line_name": fb_name,
            "confidence": 0.96,
            "level": "high",
            "auto_assigned": False,
            "matched_specifically": True,
            "needs_confirmation": False,
            "auto_confirm_sec": 0,
            "default_line": fb_id,
            "default_line_name": fb_name,
            "confirm_reason": "",
            "ocr_used": False,
            "ocr_engine": "none",
            "ocr_snippet": "",
            "vision_used": False,
            "semantic_used": False,
            "dispatch_mode": "hard_signal",
            "suggested_flow": "quick",
            "suggested_tier": "L0",
            "suggested_domain": "quick",
            "flow_reason": "轻问答直出",
            "router_engine": "",
            "router_model": "",
            "router_effort": "",
            "router_ms": 0,
            "reason": "轻量问候直出",
            "signals": [{"kind": "trivial_quick", "label": "轻量问候直出", "score": 9.0}],
            "candidates": [{
                "line": fb_id,
                "line_name": fb_name,
                "score": 9.0,
                "confidence": 0.96,
                "reason": "轻量问候直出",
                "is_default": True,
            }],
        }

    # Fast-path 0b: Read-only workspace introspection queries (goals/projects/today pulse) never belong to a
    # heavy code task and must never spawn a cold CLI subprocess to guess a project line.
    if (
        not project_only and not has_attachments
        and not image_paths
        and not mentioned_paths
        and not mentioned_files
        and not clean_exp
        and not str(focused_line or "").strip()
    ):
        from . import secretary_pulse
        pulse_chk = secretary_pulse.classify_workspace_pulse_intent(combined)
        if pulse_chk.get("is_pulse"):
            hard_named = [
                lid for lid in line_ids
                if lid != "personal" and any(str(e.get("kind") or "") == "explicit_name" for e in evidences[lid])
            ]
            target_lid = hard_named[0] if len(hard_named) == 1 else _default_fallback_line(line_ids, line_names)[0]
            target_lname = line_names.get(target_lid, target_lid)
            return {
                "line": target_lid,
                "line_name": target_lname,
                "confidence": 0.95,
                "level": "high",
                "auto_assigned": bool(hard_named),
                "matched_specifically": True,
                "needs_confirmation": False,
                "auto_confirm_sec": 0,
                "default_line": target_lid,
                "default_line_name": target_lname,
                "confirm_reason": "",
                "ocr_used": False,
                "ocr_engine": "none",
                "ocr_snippet": "",
                "vision_used": False,
                "semantic_used": False,
                "dispatch_mode": "workspace_pulse",
                "suggested_flow": "quick",
                "suggested_tier": "L0",
                "suggested_domain": "quick",
                "flow_reason": "工作台状态秒查直出",
                "router_engine": "",
                "router_model": "",
                "router_effort": "",
                "router_ms": 0,
                "reason": "工作台内省速查直出",
                "signals": [{"kind": "workspace_pulse", "label": "工作台内省速查直出", "score": 9.0}],
                "candidates": [{
                    "line": target_lid,
                    "line_name": target_lname,
                    "score": 9.0,
                    "confidence": 0.95,
                    "reason": "工作台内省速查直出",
                    "is_default": True,
                }],
            }

    def _current_top2() -> tuple[str, float, float]:
        r = sorted(
            [(lid, scores[lid]) for lid in line_ids if scores[lid] > 0.0],
            key=lambda x: (-x[1], 0 if x[0] != "personal" else 1, x[0]),
        )
        if not r:
            return "", 0.0, 0.0
        t1_id, t1_sc = r[0]
        t2_sc = r[1][1] if len(r) > 1 else 0.0
        return t1_id, t1_sc, t1_sc - t2_sc

    pre_t1_id, pre_t1, pre_margin = _current_top2()
    active_hard_kinds = _IMAGE_HARD_SIGNAL_KINDS if image_paths else _HARD_SIGNAL_KINDS
    hard_hit_lines = {
        lid for lid in line_ids
        if any(str(e.get("kind") or "") in active_hard_kinds for e in evidences[lid])
    }
    is_hard_short_circuit = bool(
        pre_t1_id
        and pre_t1_id in hard_hit_lines
        and len(hard_hit_lines) == 1
        and pre_t1 >= 5.2
        and pre_margin >= 1.5
    )

    has_non_personal = len([lid for lid in line_ids if lid != "personal"]) >= 1
    reuse_vision = bool(image_paths and isinstance(vision_signal, dict))
    has_llm_engine = bool(
        allow_llm and vision_signal is None
        and has_non_personal
        and (engine_spec is not None or provider_cfg is not None or chat_fn is not None or cli_runner_fn is not None)
    )
    engine_supports_vision = False
    if has_llm_engine and image_paths:
        if isinstance(engine_spec, dict):
            engine_supports_vision = bool(engine_spec.get("supports_vision"))
        elif isinstance(provider_cfg, dict):
            try:
                from . import providers
                engine_supports_vision = providers.provider_supports_vision(provider_cfg)
            except Exception:
                engine_supports_vision = False

    resolved_ocr_text = ""
    ocr_used = False
    ocr_engine = "none"

    def _run_ocr_once() -> None:
        nonlocal resolved_ocr_text, ocr_used, ocr_engine
        if resolved_ocr_text or ocr_used:
            return
        if ocr_text is not None:
            resolved_ocr_text = _clean_ocr_text(ocr_text, _MAX_OCR_CHARS_TOTAL)
            if resolved_ocr_text:
                ocr_used = True
                ocr_engine = "provided"
        elif allow_ocr and image_paths:
            ocr_res = extract_image_ocr_text(image_paths)
            resolved_ocr_text = str(ocr_res.get("text") or "")
            ocr_engine = str(ocr_res.get("engine") or "none")
            ocr_used = bool(ocr_res.get("image_count")) and ocr_engine not in ("none", "disabled")
        if resolved_ocr_text:
            _score_lexical_source(resolved_ocr_text, is_ocr=True)

    # Phase B: Trigger policy — Hard signals short-circuit in 0ms; fuzzy / image inputs invoke selected engine.
    vision_used = False
    vision_line = ""
    semantic_used = False
    llm_uncertain = False
    suggested_title = ""
    suggested_flow = ""
    suggested_tier = ""
    suggested_domain = ""
    flow_reason = ""
    router_engine = ""
    router_model = ""
    router_effort = ""
    router_ms = 0
    dispatch_mode = "hard_signal" if is_hard_short_circuit else "lexical_fallback"

    if not is_hard_short_circuit:
        # When explicit ocr_text was supplied OR the selected engine cannot read images natively (or no LLM),
        # extract/score local OCR before semantic routing. When native vision is available, skip redundant OCR first!
        if ocr_text is not None or not (has_llm_engine and engine_supports_vision):
            _run_ocr_once()

        # Phase C: Soft context hints (focused matter line / explicit non-locked hint)
        clean_focus = str(focused_line or "").strip()
        if clean_focus and clean_focus in scores and clean_focus != "personal":
            _add_signal(clean_focus, "focused_context", f"关联当前聚焦事项（{line_names[clean_focus]}）", 3.0)
        elif clean_exp and clean_exp in scores and clean_exp != "personal" and not line_locked:
            _add_signal(clean_exp, "soft_scope", f"当前视图工作线「{line_names[clean_exp]}」", 2.2)

        # Phase D: Lightweight Multimodal / Semantic Model Dispatch on the user's currently selected engine
        if reuse_vision or has_llm_engine:
            if reuse_vision:
                # Reuse only the project hint, never flow/tier or action fields from chat.
                target, confidence = _project_vote(vision_signal, line_names)
                llm_res = {"mode": "vision", "line": target, "confidence": confidence,
                           "reason": str(vision_signal.get("reason") or "").strip()[:48]}
            else:
                catalog = _build_project_catalog_for_llm(bundle)
                llm_res = _run_llm_line_routing(
                    user_text=combined,
                    ocr_text=resolved_ocr_text,
                    image_paths=list(image_paths or []),
                    catalog=catalog,
                    valid_line_ids=set(line_ids),
                    provider_cfg=provider_cfg,
                    engine_spec=engine_spec,
                    recent_thread=recent_thread,
                    line_names=line_names,
                    chat_fn=chat_fn,
                    cli_runner_fn=cli_runner_fn,
                )
            if isinstance(llm_res, dict):
                mode = str(llm_res.get("mode") or "semantic")
                vision_used = mode == "vision"
                semantic_used = mode == "semantic"
                dispatch_mode = "multimodal_model" if vision_used else "semantic_model"
                suggested_title = llm_res.get("suggested_title", "")
                suggested_flow = str(llm_res.get("suggested_flow") or "")
                suggested_tier = str(llm_res.get("suggested_tier") or "")
                suggested_domain = str(llm_res.get("suggested_domain") or "")
                flow_reason = str(llm_res.get("flow_reason") or "")
                router_engine = str(llm_res.get("router_engine") or "")
                router_model = str(llm_res.get("router_model") or "")
                router_effort = str(llm_res.get("router_effort") or "")
                router_ms = int(llm_res.get("router_ms") or 0)
                llm_line = str(llm_res.get("line") or "").strip()
                llm_conf = float(llm_res.get("confidence") or 0.0)
                llm_reason = str(llm_res.get("reason") or "").strip()
                # A weak visual guess used to score 5.5 by itself, above the 5.2
                # high-confidence cutoff. Treat it as uncertain, preserving independent evidence.
                if llm_line in scores and llm_line not in excl_set and llm_conf >= (0.75 if vision_used else 0.55):
                    if vision_used:
                        vision_line = llm_line
                    sig_kind = "vision_llm" if vision_used else "semantic_llm"
                    sig_pref = "图文调度" if vision_used else "语义调度"
                    if llm_line != "personal":
                        pts = 10.5 if llm_conf >= 0.75 else 5.5
                        lbl = f"{sig_pref}：{llm_reason}" if llm_reason else f"{sig_pref}命中「{line_names[llm_line]}」"
                    else:
                        pts = 10.5 if llm_conf >= 0.75 else 4.8
                        lbl = f"{sig_pref}：{llm_reason}" if llm_reason else f"{sig_pref}判为个人/通用事务"
                    # On high-confidence multimodal/semantic judgment (without hard signals), dampen noisy
                    # lexical/soft competing lines so noisy keywords never override the model's judgment.
                    if llm_conf >= 0.75:
                        other_hard_kinds = (
                            (_IMAGE_HARD_SIGNAL_KINDS | (_OCR_HARD_SIGNAL_KINDS - {"ocr_habit"}))
                            if image_paths
                            else (_HARD_SIGNAL_KINDS | _OCR_HARD_SIGNAL_KINDS)
                        )
                        for other_lid in list(scores.keys()):
                            if other_lid == llm_line:
                                continue
                            has_other_hard = any(
                                str(e.get("kind") or "") in other_hard_kinds
                                for e in evidences[other_lid]
                            )
                            if not has_other_hard and scores[other_lid] > 3.5:
                                scores[other_lid] = 3.5
                        direct_hit_lines.add(llm_line)
                    _add_signal(llm_line, sig_kind, lbl, pts)
                else:
                    llm_uncertain = True
            if image_paths and allow_ocr and not vision_used and (llm_res is None or llm_uncertain):
                # Graceful fallback: if native vision failed/timed out or degraded to blind text-only uncertain,
                # run local OCR now so screenshot text can still resolve the project accurately!
                had_ocr_before = bool(resolved_ocr_text)
                _run_ocr_once()
                if resolved_ocr_text and not had_ocr_before:
                    # Earlier uncertain judgment was made blindly (neither image nor OCR text was visible);
                    # let fresh OCR profile/entity signals decide without being vetoed by the blind call.
                    llm_uncertain = False

    # Phase E: Deictic / screenshot continuity (only when no direct or strong lexical/LLM signal fired)
    is_deictic_or_visual = bool(has_attachments or image_paths or _DEICTIC_CUE_RE.search(combined))
    max_existing_score = max(scores.values(), default=0.0)
    if not direct_hit_lines and max_existing_score < 2.2 and is_deictic_or_visual:
        th_line, th_title = recent_thread
        if th_line and th_line in scores:
            hint = f"延续本对话近期项目「{line_names[th_line]}」"
            if th_title:
                hint = f"延续本对话近期「{line_names[th_line]}」任务"
            _add_signal(th_line, "thread_continuity", hint, 2.5 if (has_attachments or image_paths) else 2.2)
        else:
            act_line, _ = recent_active
            if act_line and act_line in scores:
                _add_signal(
                    act_line,
                    "recent_active",
                    f"结合近期活跃项目「{line_names[act_line]}」",
                    1.45 if (has_attachments or image_paths) else 1.0,
                )

    # Rank candidates
    ranked = sorted(
        [(lid, scores[lid]) for lid in line_ids if scores[lid] > 0.0],
        key=lambda x: (-x[1], 0 if x[0] != "personal" else 1, x[0]),
    )

    fallback_id, fallback_name = _default_fallback_line(line_ids, line_names)
    top1_id, top1_score = ranked[0] if ranked else ("", 0.0)
    top2_score = ranked[1][1] if len(ranked) > 1 else 0.0
    margin = top1_score - top2_score

    cand_list: list[dict[str, Any]] = []
    denom = max(top1_score + top2_score, 4.0)
    for lid, sc in ranked[:4]:
        ev = sorted(evidences[lid], key=lambda e: -float(e["score"]))
        cand_list.append({
            "line": lid,
            "line_name": line_names[lid],
            "score": round(sc, 2),
            "confidence": round(min(0.98, max(0.15, sc / denom)), 2),
            "reason": ev[0]["label"] if ev else "",
            "signals": ev[:6],
        })

    def _enrich_candidates_for_picker(default_lid: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        # 1. Default line first
        def_existing = next((c for c in cand_list if c["line"] == default_lid), None)
        if default_lid and default_lid in line_names:
            out.append({
                "line": default_lid,
                "line_name": line_names[default_lid],
                "score": def_existing["score"] if def_existing else 0.0,
                "confidence": def_existing["confidence"] if def_existing else 0.35,
                "reason": (def_existing["reason"] if def_existing and def_existing.get("reason") else ("默认兜底" if default_lid == fallback_id else "默认建议")),
                "is_default": True,
            })
            seen.add(default_lid)
        # 2. Other scored candidates
        for c in cand_list:
            if c["line"] not in seen:
                out.append({**c, "is_default": False})
                seen.add(c["line"])
        # 3. Remaining non-personal project lines (up to 5 total choices)
        for lid in line_ids:
            if len(out) >= 5:
                break
            if lid == "personal" or lid in seen:
                continue
            out.append({
                "line": lid,
                "line_name": line_names[lid],
                "score": 0.0,
                "confidence": 0.15,
                "reason": "",
                "is_default": False,
            })
            seen.add(lid)
        # 4. Ensure fallback (`personal`) is always selectable
        if fallback_id and fallback_id not in seen:
            if len(out) >= 5:
                out[-1] = {
                    "line": fallback_id,
                    "line_name": fallback_name,
                    "score": 0.0,
                    "confidence": 0.35,
                    "reason": "默认兜底",
                    "is_default": False,
                }
            else:
                out.append({
                    "line": fallback_id,
                    "line_name": fallback_name,
                    "score": 0.0,
                    "confidence": 0.35,
                    "reason": "默认兜底",
                    "is_default": False,
                })
        return out

    common_meta = {
        "ocr_used": ocr_used,
        "ocr_engine": ocr_engine,
        "ocr_snippet": resolved_ocr_text[:180] if resolved_ocr_text else "",
        "vision_used": vision_used,
        "semantic_used": semantic_used,
        "dispatch_mode": dispatch_mode,
        "all_candidate_signals": {
            lid: sorted(evidences[lid], key=lambda e: -float(e["score"]))[:8]
            for lid, _ in ranked[:8]
            if evidences.get(lid)
        },
        "suggested_title": suggested_title,
        "suggested_flow": suggested_flow,
        "suggested_tier": suggested_tier,
        "suggested_domain": suggested_domain,
        "flow_reason": flow_reason,
        "router_engine": router_engine,
        "router_model": router_model,
        "router_effort": router_effort,
        "router_ms": router_ms,
    }
    has_multiple_lines = len(line_ids) > 1
    top1_ev_kinds = {str(e.get("kind") or "") for e in evidences.get(top1_id, [])} if top1_id else set()
    top1_has_hard_or_learned = bool(top1_ev_kinds & (_HARD_SIGNAL_KINDS | _OCR_HARD_SIGNAL_KINDS | {"learned_correction"}))

    # A product name elsewhere in the screenshot can outscore even a strong
    # visual vote. Do not let either source silently break a concrete disagreement.
    ocr_lines = {
        lid for lid, evidence in evidences.items()
        if any(e["kind"] in ("ocr_name", "ocr_alias", "ocr_file") and e["score"] >= 5.2 for e in evidence)
    }
    image_conflict = bool(
        (vision_line and ocr_lines and vision_line not in ocr_lines)
        or (len(ocr_lines) > 1 and vision_line != top1_id)
    )

    name_conflict = bool(ambiguous_names and not top1_ev_kinds.intersection({"explicit_name", "ocr_name"}))

    # High confidence decision (when the multimodal/semantic model explicitly judged uncertain
    # and there is no hard/learned signal, do not let noisy lexical terms auto-assign silently)
    if (not name_conflict and not image_conflict and top1_id and top1_score >= 5.2 and margin >= 1.2
            and not (llm_uncertain and not top1_has_hard_or_learned)):
        conf = round(min(0.98, 0.78 + min(0.20, (top1_score - 5.2) * 0.025 + margin * 0.015)), 2)
        top_ev = sorted(evidences[top1_id], key=lambda e: -float(e["score"]))
        reason = "；".join(e["label"] for e in top_ev[:2])
        return {
            "line": top1_id,
            "line_name": line_names[top1_id],
            "confidence": conf,
            "level": "high",
            "auto_assigned": top1_id != "personal",
            "matched_specifically": True,
            "needs_confirmation": False,
            "auto_confirm_sec": 0,
            "default_line": top1_id,
            "default_line_name": line_names[top1_id],
            "confirm_reason": "",
            "reason": reason,
            "signals": top_ev[:4],
            "candidates": [{**c, "is_default": c["line"] == top1_id} for c in cand_list],
            **common_meta,
        }

    # Medium confidence decision
    if not name_conflict and not image_conflict and top1_id and top1_score >= 2.2 and margin >= 0.55:
        conf = round(min(0.79, 0.54 + (top1_score - 2.2) * 0.06 + min(0.10, margin * 0.04)), 2)
        top_ev = sorted(evidences[top1_id], key=lambda e: -float(e["score"]))
        reason = "；".join(e["label"] for e in top_ev[:2])
        # If the ONLY signal is soft thread continuity, OR the multimodal/semantic model explicitly
        # reported uncertain with no hard/learned signal, ask user to confirm with 10s countdown
        # defaulting to `top1_id` so cross-project screenshots / fuzzy prompts never get hijacked.
        soft_kinds = _SOFT_CONTEXT_SIGNAL_KINDS if llm_uncertain else _SOFT_ONLY_SIGNAL_KINDS
        soft_only = bool(top_ev) and all(str(e.get("kind") or "") in soft_kinds for e in top_ev)
        uncertain_non_hard = bool(llm_uncertain and not top1_has_hard_or_learned)
        needs_conf = bool((soft_only or uncertain_non_hard) and has_multiple_lines)
        confirm_reason = (
            (
                f"看不太确定归哪个项目，先顺着刚才的「{line_names[top1_id]}」走可以吗？"
                if soft_only
                else f"拿不太准归哪个项目，先按「{line_names[top1_id]}」走可以吗？"
            )
            if needs_conf
            else ""
        )
        return {
            "line": top1_id,
            "line_name": line_names[top1_id],
            "confidence": conf,
            "level": "medium",
            "auto_assigned": top1_id != "personal",
            "matched_specifically": True,
            "needs_confirmation": needs_conf,
            "auto_confirm_sec": DEFAULT_AUTO_CONFIRM_SEC if needs_conf else 0,
            "default_line": top1_id,
            "default_line_name": line_names[top1_id],
            "confirm_reason": confirm_reason,
            "reason": reason,
            "signals": top_ev[:4],
            "candidates": _enrich_candidates_for_picker(top1_id) if needs_conf else [{**c, "is_default": c["line"] == top1_id} for c in cand_list],
            **common_meta,
        }

    # Ambiguous / zero-signal -> safe fallback to `personal` + candidate confirmation prompt (10s countdown)
    if name_conflict:
        common_meta["name_conflict"] = True
        fb_reason = "有多个项目名称相同"
        conf_reason = "有多个项目同名，请选择具体项目。"
    elif image_conflict:
        common_meta["image_conflict"] = True
        fb_reason = "截图中的项目线索不一致"
        conf_reason = "截图里有多个项目线索，请选择这次要处理的项目。"
    elif top1_id and top1_score >= 1.5 and margin < 0.55:
        fb_reason = f"多个项目特征接近（{line_names[top1_id]} 等），暂归入「{fallback_name}」"
        conf_reason = f"有几个项目听着挺像（{line_names[top1_id]} 等），帮我点一下归哪边吧"
    else:
        fb_reason = f"未识别到明确项目特征，暂归入「{fallback_name}」"
        conf_reason = (
            f"看图和内容拿不太准归哪个项目，帮我点一下吧（默认先放「{fallback_name}」）"
            if (has_attachments or image_paths)
            else f"拿不太准这件事归哪个项目，帮我点一下吧（默认先放「{fallback_name}」）"
        )
    needs_conf = bool(has_multiple_lines)
    enriched_cands = _enrich_candidates_for_picker(fallback_id) if needs_conf else cand_list[:4]
    if not needs_conf and fallback_id and not any(c["line"] == fallback_id for c in enriched_cands):
        enriched_cands.append({
            "line": fallback_id,
            "line_name": fallback_name,
            "score": 0.0,
            "confidence": 0.35,
            "reason": "默认兜底",
            "is_default": True,
        })
    return {
        "line": fallback_id,
        "line_name": fallback_name,
        "confidence": 0.35,
        "level": "low",
        "auto_assigned": False,
        "matched_specifically": False,
        "needs_confirmation": needs_conf,
        "auto_confirm_sec": DEFAULT_AUTO_CONFIRM_SEC if needs_conf else 0,
        "default_line": fallback_id,
        "default_line_name": fallback_name,
        "confirm_reason": conf_reason if needs_conf else "",
        "reason": fb_reason,
        "signals": [],
        "candidates": enriched_cands,
        **common_meta,
    }


def analyze_line_routing(
    db,
    text: str,
    *,
    title: str = "",
    explicit_line: str = "",
    line_locked: bool = False,
    focused_line: str = "",
    thread_id: str = "",
    ctx_paths: list[str] | None = None,
    has_attachments: bool = False,
    attachment_names: list[str] | None = None,
    attachment_ids: list[str] | None = None,
    store_root: Path | str | None = None,
    image_paths: list[str] | None = None,
    ocr_text: str | None = None,
    allow_ocr: bool = True,
    allow_llm: bool = False,
    agent: str = "",
    model_params: dict | None = None,
    provider_cfg: dict | None = None,
    chat_fn: Any = None,
    cli_runner_fn: Any = None,
    excluded_lines: set[str] | list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Analyze project line + flow/tier *before* dispatching.

    Trigger strategy: hard signals short-circuit in 0ms; fuzzy text or images invoke
    the user's currently selected engine (API or CLI with tools disabled) at lowest thinking
    with rich entered project contexts, falling back cleanly to local OCR + lexical + 10s dock.
    """
    bundle = _build_project_profiles(db)
    line_names: dict[str, str] = bundle["line_names"]

    eff_img_paths = [str(p).strip() for p in (image_paths or []) if str(p or "").strip()]
    eff_att_names = [str(n).strip() for n in (attachment_names or []) if str(n or "").strip()]
    if attachment_ids:
        res_imgs, res_names = resolve_attachment_image_paths(db, attachment_ids, store_root=store_root)
        for p in res_imgs:
            if p not in eff_img_paths:
                eff_img_paths.append(p)
        for nm in res_names:
            if nm not in eff_att_names:
                eff_att_names.append(nm)

    recent_th = _recent_thread_project_line(db, thread_id, line_names)
    recent_act = _recent_active_project_line(db, line_names)

    eff_engine = None
    if allow_llm:
        try:
            eff_engine = _resolve_routing_engine(
                db,
                store_root,
                agent=agent,
                model_params=model_params,
                provider_cfg=provider_cfg,
            )
        except Exception:
            eff_engine = None

    return _score_bundle_and_decide(
        bundle=bundle,
        text=text,
        title=title,
        explicit_line=explicit_line,
        line_locked=line_locked,
        focused_line=focused_line,
        ctx_paths=ctx_paths,
        has_attachments=bool(has_attachments or attachment_ids or eff_img_paths),
        attachment_names=eff_att_names,
        image_paths=eff_img_paths,
        ocr_text=ocr_text,
        allow_ocr=allow_ocr,
        allow_llm=allow_llm,
        provider_cfg=provider_cfg,
        engine_spec=eff_engine,
        chat_fn=chat_fn,
        cli_runner_fn=cli_runner_fn,
        recent_thread=recent_th,
        recent_active=recent_act,
        excluded_lines=excluded_lines,
    )


def analyze_line_routing_outside_tx(
    store,
    text: str,
    *,
    title: str = "",
    explicit_line: str = "",
    line_locked: bool = False,
    focused_line: str = "",
    thread_id: str = "",
    ctx_paths: list[str] | None = None,
    has_attachments: bool = False,
    attachment_names: list[str] | None = None,
    attachment_ids: list[str] | None = None,
    ocr_text: str | None = None,
    vision_signal: dict | None = None,
    allow_ocr: bool = True,
    project_only: bool = False,
    allow_llm: bool = True,
    agent: str = "",
    model_params: dict | None = None,
    chat_fn: Any = None,
    cli_runner_fn: Any = None,
    excluded_lines: set[str] | list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Score outside DB locks. Reuse caller-provided OCR (even empty) and the current
    turn's optional {line, confidence, reason} vision result without a second model call.
    """
    with store.read() as db:
        bundle = _build_project_profiles(db)
        line_names: dict[str, str] = bundle["line_names"]
        eff_att_names = [str(n).strip() for n in (attachment_names or []) if str(n or "").strip()]
        eff_img_paths: list[str] = []
        if attachment_ids:
            res_imgs, res_names = resolve_attachment_image_paths(db, attachment_ids, store_root=store.root)
            eff_img_paths = res_imgs
            for nm in res_names:
                if nm not in eff_att_names:
                    eff_att_names.append(nm)
        recent_th = _recent_thread_project_line(db, thread_id, line_names)
        recent_act = _recent_active_project_line(db, line_names)
        eff_engine = None
        if allow_llm and vision_signal is None and ((chat_fn is None and cli_runner_fn is None) or agent or model_params):
            try:
                eff_engine = _resolve_routing_engine(
                    db,
                    store.root,
                    agent=agent,
                    model_params=model_params,
                )
            except Exception:
                eff_engine = None

    return _score_bundle_and_decide(
        project_only=project_only,
        bundle=bundle,
        text=text,
        title=title,
        explicit_line=explicit_line,
        line_locked=line_locked,
        focused_line=focused_line,
        ctx_paths=ctx_paths,
        has_attachments=bool(has_attachments or attachment_ids or eff_img_paths),
        attachment_names=eff_att_names,
        image_paths=eff_img_paths,
        ocr_text=ocr_text,
        vision_signal=vision_signal,
        allow_ocr=allow_ocr,
        allow_llm=allow_llm,
        engine_spec=eff_engine,
        chat_fn=chat_fn,
        cli_runner_fn=cli_runner_fn,
        recent_thread=recent_th,
        recent_active=recent_act,
        excluded_lines=excluded_lines,
    )


def save_task_routing_decision(db, item_id: str, decision: dict[str, Any]) -> None:
    """Persist the pre-dispatch project routing trace in meta (additive-only)."""
    clean_id = str(item_id or "").strip()
    if not clean_id or not isinstance(decision, dict):
        return
    payload = {
        "line": str(decision.get("line") or ""),
        "line_name": str(decision.get("line_name") or ""),
        "confidence": float(decision.get("confidence") or 0.0),
        "level": str(decision.get("level") or "low"),
        "auto_assigned": bool(decision.get("auto_assigned")),
        "matched_specifically": bool(decision.get("matched_specifically")),
        "reason": str(decision.get("reason") or "")[:240],
        "signals": list(decision.get("signals") or [])[:4],
        "candidates": list(decision.get("candidates") or [])[:5],
        "ocr_used": bool(decision.get("ocr_used")),
        "vision_used": bool(decision.get("vision_used")),
        "semantic_used": bool(decision.get("semantic_used")),
        "dispatch_mode": str(decision.get("dispatch_mode") or "")[:32],
        "suggested_flow": str(decision.get("suggested_flow") or "")[:24],
        "suggested_tier": str(decision.get("suggested_tier") or "")[:8],
        "suggested_domain": str(decision.get("suggested_domain") or "")[:24],
        "flow_reason": str(decision.get("flow_reason") or "")[:80],
        "router_engine": str(decision.get("router_engine") or "")[:64],
        "router_model": str(decision.get("router_model") or "")[:80],
        "router_effort": str(decision.get("router_effort") or "")[:24],
        "router_ms": int(decision.get("router_ms") or 0),
        "decided_at": now(),
    }
    if decision.get("confirmed_by"):
        payload["confirmed_by"] = str(decision["confirmed_by"])[:24]
    if decision.get("reassigned_from"):
        payload["reassigned_from"] = str(decision["reassigned_from"])
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (TASK_LINE_ROUTING_META_PREFIX + clean_id, pack(payload)),
    )


def get_task_routing_decision(db, item_id: str) -> dict[str, Any] | None:
    row = db.execute(
        "SELECT value FROM meta WHERE key=?",
        (TASK_LINE_ROUTING_META_PREFIX + str(item_id or "").strip(),),
    ).fetchone()
    if not row or not row[0]:
        return None
    try:
        parsed = json.loads(row[0])
        return parsed if isinstance(parsed, dict) else None
    except ValueError:
        return None


def format_colloquial_routing_cue(
    routing_info: dict[str, Any] | None,
    line_name: str = "",
) -> str:
    """Turn a structured routing decision into one brief, warm, colloquial clause for Vixi's chat reply.

    Detailed diagnostic provenance (`reason` / `signals`) stays on metadata/tooltips, while the visible
    message weaves only a light spoken cue (no debug brackets, no raw n-gram terms).
    """
    info = routing_info if isinstance(routing_info, dict) else {}
    lname = str(line_name or info.get("line_name") or "").strip()
    if not lname:
        return ""
    line_md = f"**{lname}**"
    level = str(info.get("level") or "").strip().lower()
    confirmed_by = str(info.get("confirmed_by") or "").strip().lower()
    reason = str(info.get("reason") or "").strip()

    if confirmed_by == "user":
        return f"按你选的归到 {line_md}"
    if confirmed_by == "countdown":
        return f"先按默认的归到 {line_md}"
    if level == "explicit":
        return f"按你这边选定的归到 {line_md}"
    if level == "low":
        return ""

    signals = info.get("signals") if isinstance(info.get("signals"), list) else []
    top_kind = ""
    for sig in signals:
        if isinstance(sig, dict) and str(sig.get("kind") or "").strip():
            top_kind = str(sig.get("kind") or "").strip().lower()
            break

    if top_kind == "ocr_name":
        return f"看截图是 {line_md} 的界面"
    if top_kind == "ocr_file":
        return f"看图里提到了 {line_md} 的文件"
    if top_kind in ("ocr_alias", "ocr_profile", "ocr_habit", "vision_llm"):
        return f"看截图像是 {line_md} 这边的"
    if top_kind in ("explicit_name", "alias_segment", "shared_segment"):
        return f"看到你提到了 {line_md}"
    if top_kind in ("path_match", "file_match"):
        return f"看你提到了 {line_md} 里的文件"
    if top_kind in ("habit_match", "learned_correction"):
        return f"照你平时的习惯先归到 {line_md}"
    if top_kind in ("profile_terms", "semantic_llm"):
        return f"听着像是 {line_md} 这边的事"
    if top_kind in ("focused_context", "thread_continuity"):
        return f"顺着咱们刚才聊的 {line_md}"
    if top_kind in ("recent_active", "soft_scope"):
        return f"先顺手归到 {line_md} 这边"

    if reason:
        if "图中" in reason or "图像" in reason or "截图" in reason:
            return f"看截图像是 {line_md} 这边的"
        if "文件" in reason or "目录" in reason:
            return f"看你提到了 {line_md} 里的文件"
        if "习惯" in reason or "偏好" in reason:
            return f"照你平时的习惯先归到 {line_md}"
        if "延续" in reason or "聚焦" in reason:
            return f"顺着咱们刚才聊的 {line_md}"
        if "提及" in reason or "标识" in reason:
            return f"看到你提到了 {line_md}"
        if "手动确认" in reason or "选定" in reason:
            return f"按你选的归到 {line_md}"
        return f"听着像是 {line_md} 这边的事"
    return ""


def routing_decisions_map(db) -> dict[str, dict[str, Any]]:
    """Batch-load all persisted `task_line_routing:*` decisions for snapshot()."""
    from .store import meta_prefix_rows
    out: dict[str, dict[str, Any]] = {}
    for r in meta_prefix_rows(db, TASK_LINE_ROUTING_META_PREFIX):
        key = str(r["key"] or "")
        item_id = key[len(TASK_LINE_ROUTING_META_PREFIX):].strip()
        if not item_id or not r["value"]:
            continue
        try:
            parsed = json.loads(r["value"])
            if isinstance(parsed, dict):
                out[item_id] = parsed
        except ValueError:
            continue
    return out


def reassign_task_line(
    db,
    item_id: str,
    target_line: str,
    *,
    record_learning: bool = True,
) -> dict[str, Any]:
    """Safely move a task/candidate to another project line and learn from the correction."""
    clean_id = str(item_id or "").strip()
    clean_line = str(target_line or "").strip()
    if not clean_id or not clean_line:
        raise Problem("缺少任务 ID 或目标工作线")
    line_row = db.execute("SELECT id, name FROM lines WHERE id=?", (clean_line,)).fetchone()
    if not line_row:
        raise Problem("目标工作线不存在", 404)
    cand = db.execute("SELECT id, line, title, body FROM candidates WHERE id=?", (clean_id,)).fetchone()
    if not cand:
        raise Problem("任务或草案不存在", 404)

    old_line = str(cand["line"] or "").strip()
    new_line = str(line_row["id"])
    new_name = str(line_row["name"] or new_line)
    old_row = db.execute("SELECT name FROM lines WHERE id=?", (old_line,)).fetchone()
    old_name = str(old_row["name"] or old_line) if old_row else old_line
    task_row = db.execute("SELECT id, status FROM tasks WHERE id=?", (clean_id,)).fetchone()
    task_status = str(task_row["status"] or "") if task_row else ""

    if old_line == new_line:
        return {
            "ok": True,
            "id": clean_id,
            "old_line": old_line,
            "line": new_line,
            "line_name": new_name,
            "changed": False,
            "status": task_status,
        }

    stamp = now()
    # Moving a pending draft changes the scope the user is confirming.
    db.execute("""
        UPDATE candidates SET line=?, version=version+CASE WHEN status='pending' THEN 1 ELSE 0 END
        WHERE id=?
    """, (new_line, clean_id))
    if task_row:
        db.execute("UPDATE tasks SET line=?, updated=? WHERE id=?", (new_line, stamp, clean_id))
        # Reset bound native CLI session so the next turn starts cleanly in the new cwd.
        try:
            from . import task_sessions
            task_sessions.clear_task_sessions(db, clean_id)
        except Exception:
            db.execute("DELETE FROM meta WHERE key=?", (f"task_session:{clean_id}",))

    # Refresh inherited defaults only before any work has completed. Never switch
    # providers or change an active lease as a side effect of moving a task.
    from . import composer_models
    composer_models.reassign_execution(db, clean_id, new_line)

    # Update secondary tables that cache `line` (best-effort for optional tables)
    for sql, params in (
        ("UPDATE task_context_cards SET line=? WHERE task=?", (new_line, clean_id)),
        ("UPDATE task_artifacts SET line=? WHERE task=?", (new_line, clean_id)),
        ("UPDATE task_turn_changes SET line=? WHERE task=?", (new_line, clean_id)),
        ("UPDATE notes SET line=? WHERE task=?", (new_line, clean_id)),
        ("UPDATE usage_records SET line=? WHERE task=?", (new_line, clean_id)),
        ("UPDATE bot_task_nodes SET line=?, updated_at=? WHERE linked_task_id=?", (new_line, stamp, clean_id)),
        ("UPDATE work_tracks SET line=?, updated=? WHERE entity_kind='task' AND entity_id=?", (new_line, stamp, clean_id)),
        (
            "UPDATE work_track_items SET line=?, updated=? WHERE track_id IN (SELECT id FROM work_tracks WHERE entity_kind='task' AND entity_id=?)",
            (new_line, stamp, clean_id),
        ),
    ):
        try:
            db.execute(sql, params)
        except sqlite3.OperationalError:
            continue

    # Update linked bot_matters, their projected DAG nodes, and dedicated matter threads
    try:
        matter_ids: set[str] = set()
        for r in rows(
            db,
            "SELECT matter_id FROM bot_matter_links WHERE source_kind IN ('task','candidate') AND source_id=?",
            (clean_id,),
        ):
            matter_ids.add(str(r["matter_id"]))
        for r in rows(
            db,
            "SELECT id FROM bot_matters WHERE source_fingerprint IN (?, ?)",
            (f"task:{clean_id}", f"cand:{clean_id}"),
        ):
            matter_ids.add(str(r["id"]))
        for mid in matter_ids:
            m_row = db.execute("SELECT thread_id FROM bot_matters WHERE id=?", (mid,)).fetchone()
            db.execute("UPDATE bot_matters SET line=?, updated_at=? WHERE id=?", (new_line, stamp, mid))
            try:
                db.execute("UPDATE bot_task_nodes SET line=?, updated_at=? WHERE matter_id=?", (new_line, stamp, mid))
            except sqlite3.OperationalError:
                pass
            # Also keep any work_tracks linked as evidence on this matter aligned with the new project line
            try:
                linked_trks = [
                    str(tr["source_id"])
                    for tr in rows(
                        db,
                        "SELECT source_id FROM bot_matter_links WHERE matter_id=? AND source_kind='work_track'",
                        (mid,),
                    )
                    if str(tr["source_id"] or "").strip()
                ]
                for trk_id in linked_trks:
                    db.execute("UPDATE work_tracks SET line=?, updated=? WHERE id=?", (new_line, stamp, trk_id))
                    db.execute("UPDATE work_track_items SET line=?, updated=? WHERE track_id=?", (new_line, stamp, trk_id))
            except sqlite3.OperationalError:
                pass
            m_tid = str(m_row["thread_id"] or "").strip() if m_row else ""
            if m_tid:
                try:
                    # Keep dedicated matter thread's line aligned (never touch global Veeco Bot or Bot Group member threads)
                    is_shared_bot_chat = bool(
                        db.execute(
                            "SELECT 1 FROM meta WHERE key='veeco_bot:active_thread_id' AND value=?",
                            (m_tid,),
                        ).fetchone()
                        or db.execute(
                            "SELECT 1 FROM bot_group_members WHERE thread_id=? LIMIT 1",
                            (m_tid,),
                        ).fetchone()
                    )
                    if not is_shared_bot_chat:
                        db.execute("UPDATE agent_threads SET line=?, updated=? WHERE id=? AND trim(line) <> ''", (new_line, stamp, m_tid))
                except sqlite3.OperationalError:
                    pass
    except sqlite3.OperationalError:
        pass

    # Keep uploaded attachments bound to this task aligned with the new line
    try:
        for meta_key in (f"cand_attachments:{clean_id}", f"attachments:{clean_id}"):
            att_row = db.execute("SELECT value FROM meta WHERE key=?", (meta_key,)).fetchone()
            if not (att_row and att_row[0]):
                continue
            att_list = json.loads(att_row[0])
            if not isinstance(att_list, list):
                continue
            for item in att_list:
                aid = str(item.get("id") or "").strip() if isinstance(item, dict) else ""
                if not aid:
                    continue
                up_row = db.execute("SELECT value FROM meta WHERE key=?", (f"upload:{aid}",)).fetchone()
                if up_row and up_row[0]:
                    umeta = json.loads(up_row[0])
                    if isinstance(umeta, dict) and umeta.get("line") in (old_line, "personal", ""):
                        umeta["line"] = new_line
                        db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (f"upload:{aid}", pack(umeta)))
    except (ValueError, sqlite3.OperationalError):
        pass

    # Update Bot thread message cards referencing this task so UI & future continuity reflect the new line
    try:
        like_pat = f"%{clean_id}%"
        for m in rows(
            db,
            "SELECT id, content, cards FROM agent_messages WHERE role='assistant' AND cards LIKE ?",
            (like_pat,),
        ):
            try:
                cards = json.loads(m["cards"] or "[]")
            except ValueError:
                continue
            if not isinstance(cards, list):
                continue
            touched = False
            is_attention_msg = False
            is_candidate_card = False
            for c in cards:
                if isinstance(c, dict) and str(c.get("id") or "") == clean_id:
                    c["line"] = new_line
                    c["line_name"] = new_name
                    c["routing_level"] = "explicit"
                    c["routing_reason"] = f"已手动改派至「{new_name}」"
                    if c.get("attention"):
                        is_attention_msg = True
                    if str(c.get("kind") or "") == "candidate":
                        if task_row:
                            c["kind"] = "task"
                            c.pop("note", None)
                        else:
                            is_candidate_card = True
                    touched = True
            if touched:
                new_content = str(m["content"] or "")
                if not is_attention_msg:
                    if is_candidate_card:
                        new_content = f"已将任务草案改派到 **{new_name}**。"
                    else:
                        new_content = f"好哒，已经帮你把这件事改派到 **{new_name}** 啦～ 以后遇到类似的我会记得优先归到这边，进度我继续帮你盯着。"
                db.execute(
                    "UPDATE agent_messages SET content=?, cards=? WHERE id=?",
                    (new_content, pack(cards), m["id"]),
                )
    except sqlite3.OperationalError:
        pass

    if task_row:
        event(db, clean_id, "line_reassigned", f"所属项目已从「{old_name}」改派至「{new_name}」")

    prev_rt = get_task_routing_decision(db, clean_id) or {}
    save_task_routing_decision(
        db,
        clean_id,
        {
            "line": new_line,
            "line_name": new_name,
            "confidence": 1.0,
            "level": "explicit",
            "auto_assigned": False,
            "matched_specifically": True,
            "reason": f"已手动改派至「{new_name}」",
            "reassigned_from": old_line,
            "ocr_used": bool(prev_rt.get("ocr_used")),
            "vision_used": bool(prev_rt.get("vision_used")),
            "semantic_used": bool(prev_rt.get("semantic_used")),
            "dispatch_mode": str(prev_rt.get("dispatch_mode") or ""),
            "suggested_flow": str(prev_rt.get("suggested_flow") or ""),
            "suggested_tier": str(prev_rt.get("suggested_tier") or ""),
            "suggested_domain": str(prev_rt.get("suggested_domain") or ""),
            "flow_reason": str(prev_rt.get("flow_reason") or ""),
            "router_engine": str(prev_rt.get("router_engine") or ""),
            "router_model": str(prev_rt.get("router_model") or ""),
            "router_effort": str(prev_rt.get("router_effort") or ""),
            "router_ms": int(prev_rt.get("router_ms") or 0),
        },
    )

    learned = {"recorded": False}
    if record_learning:
        sample_text = f"{cand['title'] or ''}\n{str(cand['body'] or '')[:400]}"
        learned = record_routing_correction(db, sample_text, old_line, new_line, item_id=clean_id)
        try:
            from . import intent_feedback
            intent_feedback.on_candidate_reassigned(
                db, clean_id, old_line, new_line, old_name=old_name, new_name=new_name
            )
        except Exception:
            pass
    else:
        invalidate_cache()

    return {
        "ok": True,
        "id": clean_id,
        "old_line": old_line,
        "old_line_name": old_name,
        "line": new_line,
        "line_name": new_name,
        "changed": True,
        "status": task_status,
        "learned": learned,
    }
