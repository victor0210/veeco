"""Hardened allowlist HTML preview sanitizer, scoped HMAC media tokens, and CSP builder."""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
from html.parser import HTMLParser
import os
from pathlib import Path
import re
import secrets
import threading
import time
from urllib.parse import urlsplit

from . import artifacts, relay_client
from .store import Problem

MAX_HTML_PREVIEW_BYTES = 2 * 1024 * 1024
DEFAULT_MEDIA_TOKEN_TTL = 600

_KEY_LOCK = threading.Lock()
_KEY_CACHE: dict[str, bytes] = {}

_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_PROXIED_MEDIA_SRC_RE = re.compile(r"^\.\./([0-9a-f]{24})/raw\?mt=([A-Za-z0-9._-]+)$")
_SAFE_HOST_RE = re.compile(r"^(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::\d{1,5})?$")
_SAFE_FRAGMENT_RE = re.compile(r"^#[A-Za-z0-9_.:-]+$")
_SAFE_DIM_RE = re.compile(r"^\d{1,5}(?:%|px)?$")
_SAFE_INT_RE = re.compile(r"^\d{1,4}$")
_SAFE_SCOPE_RE = re.compile(r"^(?:row|col|rowgroup|colgroup)$", re.I)
_SAFE_DIR_RE = re.compile(r"^(?:ltr|rtl|auto)$", re.I)
_SAFE_PRELOAD_VALUES = frozenset({"none", "metadata", "auto"})
_SAFE_SOURCE_TYPE_RE = re.compile(r"^(?:audio|video)/[A-Za-z0-9.+-]+(?:\s*;\s*codecs\s*=\s*['\"]?[A-Za-z0-9.,\s_-]+['\"]?)?$", re.I)

_VOID_SKIP_TAGS = frozenset({
    "meta", "link", "base", "input", "embed", "frame", "track",
})
_SKIP_SUBTREE_TAGS = frozenset({
    "script", "iframe", "object", "applet", "frameset",
    "form", "svg", "math", "template", "noscript", "noembed", "noframes",
    "xmp", "plaintext", "textarea", "select", "button",
    "title", "portal", "canvas",
})

_VOID_TAGS = frozenset({"br", "hr", "img", "source", "col"})

_ALLOWED_TAGS = frozenset({
    "html", "head", "body", "main", "article", "section", "header", "footer",
    "nav", "aside", "div", "span", "p", "br", "hr",
    "h1", "h2", "h3", "h4", "h5", "h6",
    "ul", "ol", "li", "dl", "dt", "dd",
    "table", "thead", "tbody", "tfoot", "tr", "th", "td", "caption", "colgroup", "col",
    "details", "summary", "figure", "figcaption", "blockquote", "pre", "code",
    "strong", "b", "em", "i", "u", "s", "del", "ins", "mark", "small", "sub", "sup",
    "abbr", "kbd", "samp",
    "audio", "video", "source", "img", "a", "style",
})

_GLOBAL_ATTRS = frozenset({"class", "id", "title", "lang", "dir", "style"})
_TAG_ATTRS: dict[str, frozenset[str]] = {
    "th": frozenset({"colspan", "rowspan", "scope", "headers"}),
    "td": frozenset({"colspan", "rowspan", "headers"}),
    "col": frozenset({"span"}),
    "colgroup": frozenset({"span"}),
    "details": frozenset({"open"}),
    "img": frozenset({"src", "alt", "width", "height"}),
    "audio": frozenset({"src", "controls", "preload", "muted", "loop"}),
    "video": frozenset({"src", "poster", "controls", "preload", "muted", "loop", "playsinline", "width", "height"}),
    "source": frozenset({"src", "type"}),
    "a": frozenset({"href"}),
}

_CSS_COMMENT_RE = re.compile(r"/\*[\s\S]*?\*/")
_CSS_FORBIDDEN_RE = re.compile(
    r"\\|@import|@charset|@namespace|url\s*\(|image-set\s*\(|expression\s*\(|behavior\s*:|-moz-binding|javascript\s*:|data\s*:|</style|<|>",
    re.I,
)
_CSS_STYLE_CLOSE_RE = re.compile(r"</\s*style", re.I)

_BASE_PREVIEW_STYLE = (
    "*{box-sizing:border-box}"
    "body{margin:0;padding:18px 20px;font:14px/1.6 -apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#18181b;background:#ffffff}"
    "h1,h2,h3,h4{margin:1.1em 0 .45em;line-height:1.3}"
    "p,ul,ol,blockquote,table,details,figure{margin:.75em 0}"
    "table{width:100%;border-collapse:collapse;font-size:13px}"
    "th,td{border:1px solid #e4e4e7;padding:7px 10px;text-align:left;vertical-align:top}"
    "th{background:#f4f4f5;font-weight:600}"
    "details{border:1px solid #e4e4e7;border-radius:8px;padding:8px 12px;background:#fafafa}"
    "summary{cursor:pointer;font-weight:600}"
    "pre,code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12.5px}"
    "pre{padding:10px 12px;background:#f4f4f5;border-radius:6px;overflow:auto}"
    "img,video{max-width:100%;height:auto;border-radius:6px}"
    "audio{max-width:100%;width:100%;margin-top:4px}"
)


def _b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _load_or_create_key(store_root: Path | str) -> bytes:
    root = Path(store_root).resolve()
    key_id = str(root)
    with _KEY_LOCK:
        cached = _KEY_CACHE.get(key_id)
        if cached:
            return cached
        key_path = root / ".preview-token-key"
        try:
            if key_path.is_file() and not key_path.is_symlink():
                raw = key_path.read_bytes()
                if len(raw) >= 32:
                    _KEY_CACHE[key_id] = raw[:32]
                    return raw[:32]
        except OSError:
            pass
        key = secrets.token_bytes(32)
        try:
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(str(key_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, key)
            finally:
                os.close(fd)
        except OSError:
            # Keep in-process secret if root is temporarily read-only (tests).
            pass
        _KEY_CACHE[key_id] = key
        return key


def mint_media_token(store_root: Path | str, *, aid: str, line: str, ttl_sec: int = DEFAULT_MEDIA_TOKEN_TTL) -> str:
    exp = int(time.time()) + max(30, min(3600, int(ttl_sec or DEFAULT_MEDIA_TOKEN_TTL)))
    key = _load_or_create_key(store_root)
    msg = f"media:v1:{aid}:{line}:{exp}".encode("utf-8")
    sig = _b64u(hmac.new(key, msg, hashlib.sha256).digest())
    return f"v1.{exp}.{sig}"


def verify_media_token(store_root: Path | str, token: str, *, expected_aid: str, expected_line: str) -> bool:
    clean = str(token or "").strip()
    if not clean or not _SAFE_TOKEN_RE.match(clean):
        return False
    parts = clean.split(".")
    if len(parts) != 3 or parts[0] != "v1":
        return False
    try:
        exp = int(parts[1])
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    key = _load_or_create_key(store_root)
    msg = f"media:v1:{expected_aid}:{expected_line}:{exp}".encode("utf-8")
    expected_sig = _b64u(hmac.new(key, msg, hashlib.sha256).digest())
    return hmac.compare_digest(parts[2], expected_sig)


def mint_proxy_media_token(
    store_root: Path | str,
    *,
    peer_id: str,
    aid: str,
    mini_mt: str,
    ttl_sec: int = DEFAULT_MEDIA_TOKEN_TTL,
) -> str:
    exp = int(time.time()) + max(30, min(3600, int(ttl_sec or DEFAULT_MEDIA_TOKEN_TTL)))
    key = _load_or_create_key(store_root)
    mt_hash = hashlib.sha256(str(mini_mt or "").encode("utf-8")).hexdigest()
    msg = f"pmedia:v1:{peer_id}:{aid}:{mt_hash}:{exp}".encode("utf-8")
    sig = _b64u(hmac.new(key, msg, hashlib.sha256).digest())
    return f"p1.{exp}.{sig}"


def verify_proxy_media_token(
    store_root: Path | str,
    token: str,
    *,
    expected_peer_id: str,
    expected_aid: str,
    expected_mini_mt: str,
) -> bool:
    clean = str(token or "").strip()
    if not clean or not expected_mini_mt or not _SAFE_TOKEN_RE.match(clean):
        return False
    parts = clean.split(".")
    if len(parts) != 3 or parts[0] != "p1":
        return False
    try:
        exp = int(parts[1])
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    key = _load_or_create_key(store_root)
    mt_hash = hashlib.sha256(str(expected_mini_mt).encode("utf-8")).hexdigest()
    msg = f"pmedia:v1:{expected_peer_id}:{expected_aid}:{mt_hash}:{exp}".encode("utf-8")
    expected_sig = _b64u(hmac.new(key, msg, hashlib.sha256).digest())
    return hmac.compare_digest(parts[2], expected_sig)


def _strip_css_comments(text: str) -> str:
    cur = str(text or "")
    for _ in range(8):
        nxt = _CSS_COMMENT_RE.sub("", cur)
        if nxt == cur:
            break
        cur = nxt
    return cur.replace("/*", "").replace("*/", "")


def _sanitize_css_decls(raw: str) -> str:
    cleaned = _strip_css_comments(raw)
    cleaned = _CSS_STYLE_CLOSE_RE.sub("", cleaned)
    kept: list[str] = []
    for part in cleaned.split(";"):
        decl = part.strip()
        if not decl or ":" not in decl:
            continue
        if _CSS_FORBIDDEN_RE.search(decl):
            continue
        prop, val = decl.split(":", 1)
        p_clean = prop.strip().lower()
        v_clean = val.strip()
        if not re.fullmatch(r"[a-z-]+", p_clean):
            continue
        if p_clean == "position" and v_clean.lower() in ("fixed", "sticky"):
            continue
        if not v_clean or _CSS_FORBIDDEN_RE.search(v_clean):
            continue
        kept.append(f"{p_clean}:{v_clean}")
    return ";".join(kept)


def _sanitize_css_block(raw: str) -> str:
    cleaned = _strip_css_comments(raw)
    cleaned = _CSS_STYLE_CLOSE_RE.sub("", cleaned)
    if not cleaned.strip():
        return ""
    out_rules: list[str] = []
    idx = 0
    n = len(cleaned)
    while idx < n:
        brace_open = cleaned.find("{", idx)
        if brace_open < 0:
            break
        selector = cleaned[idx:brace_open].strip()
        # Find matching closing brace (drop nested @-rules safely)
        depth = 1
        j = brace_open + 1
        while j < n and depth > 0:
            if cleaned[j] == "{":
                depth += 1
            elif cleaned[j] == "}":
                depth -= 1
            j += 1
        if depth != 0:
            break
        body = cleaned[brace_open + 1 : j - 1]
        idx = j
        sel_low = selector.lower()
        if not selector or _CSS_FORBIDDEN_RE.search(selector):
            continue
        if sel_low.startswith("@"):
            if sel_low.startswith(("@media", "@supports")):
                inner = _sanitize_css_block(body)
                if inner:
                    out_rules.append(f"{selector}{{{inner}}}")
            continue
        decls = _sanitize_css_decls(body)
        if decls:
            out_rules.append(f"{selector}{{{decls}}}")
    return "\n".join(out_rules)


def _safe_attr_str(val: str | None) -> str:
    return html.escape(str(val or ""), quote=True)


def _is_external_or_unsafe_url(raw: str) -> bool:
    s = str(raw or "").strip()
    if not s or s.startswith("//") or s.startswith("/"):
        return True
    if "\x00" in s or "\\" in s:
        return True
    low = s.lower()
    if re.match(r"^[a-z][a-z0-9+.-]*:", low):
        return True
    return False


class _SafeHtmlSanitizer(HTMLParser):
    def __init__(self, *, resolve_media_fn):
        super().__init__(convert_charrefs=False)
        self._resolve_media = resolve_media_fn
        self._out: list[str] = []
        self._skip_stack: list[str] = []
        self._in_style = False
        self._style_buf: list[str] = []
        self._media_stack: list[str] = []
        self._emitted_head_style = False

    def _emit_attr_pair(self, name: str, val: str | None) -> str:
        if val is None:
            return f" {name}"
        return f' {name}="{_safe_attr_str(val)}"'

    def _sanitize_attrs(self, tag: str, attrs: list[tuple[str, str | None]]) -> list[tuple[str, str | None]]:
        allowed = _GLOBAL_ATTRS | _TAG_ATTRS.get(tag, frozenset())
        kept: list[tuple[str, str | None]] = []
        seen: set[str] = set()
        for raw_k, raw_v in attrs:
            k = str(raw_k or "").strip().lower()
            if not k or k.startswith("on") or k not in allowed or k in seen:
                continue
            v = "" if raw_v is None else str(raw_v)
            if k == "style":
                clean_s = _sanitize_css_decls(v)
                if clean_s:
                    kept.append((k, clean_s))
                    seen.add(k)
                continue
            if k == "href" and tag == "a":
                sv = v.strip()
                if _SAFE_FRAGMENT_RE.match(sv):
                    kept.append((k, sv))
                    seen.add(k)
                continue
            if k == "src" and tag in ("img", "audio", "video", "source"):
                if _is_external_or_unsafe_url(v):
                    continue
                if tag == "img":
                    expect_kinds = ("image",)
                elif tag == "audio":
                    expect_kinds = ("audio",)
                elif tag == "video":
                    expect_kinds = ("video", "audio")
                else:
                    enclosing = self._media_stack[-1] if self._media_stack else ""
                    if enclosing == "audio":
                        expect_kinds = ("audio",)
                    elif enclosing == "video":
                        expect_kinds = ("video", "audio")
                    else:
                        continue
                rewritten = self._resolve_media(v.strip(), expect_kinds)
                if rewritten:
                    kept.append((k, rewritten))
                    seen.add(k)
                continue
            if k == "poster" and tag == "video":
                if _is_external_or_unsafe_url(v):
                    continue
                rewritten = self._resolve_media(v.strip(), ("image",))
                if rewritten:
                    kept.append((k, rewritten))
                    seen.add(k)
                continue
            if k == "type" and tag == "source":
                if _SAFE_SOURCE_TYPE_RE.match(v.strip()):
                    kept.append((k, v.strip()))
                    seen.add(k)
                continue
            if k in ("width", "height"):
                if _SAFE_DIM_RE.match(v.strip()):
                    kept.append((k, v.strip()))
                    seen.add(k)
                continue
            if k in ("colspan", "rowspan", "span"):
                if _SAFE_INT_RE.match(v.strip()):
                    kept.append((k, v.strip()))
                    seen.add(k)
                continue
            if k == "scope" and not _SAFE_SCOPE_RE.match(v.strip()):
                continue
            if k == "dir" and not _SAFE_DIR_RE.match(v.strip()):
                continue
            if k == "preload":
                pv = v.strip().lower()
                if pv in _SAFE_PRELOAD_VALUES:
                    kept.append((k, pv))
                    seen.add(k)
                continue
            if k in ("controls", "muted", "loop", "playsinline", "open"):
                kept.append((k, None))
                seen.add(k)
                continue
            kept.append((k, v[:500]))
            seen.add(k)
        if tag in ("audio", "video"):
            if "controls" not in seen:
                kept.append(("controls", None))
            if "preload" not in seen:
                kept.append(("preload", "metadata"))
            else:
                kept = [(ak, "metadata" if ak == "preload" else av) for ak, av in kept]
        return kept

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = str(tag or "").strip().lower()
        if t in _VOID_SKIP_TAGS:
            return
        if t in _SKIP_SUBTREE_TAGS:
            self._skip_stack.append(t)
            return
        if self._skip_stack:
            return
        if t == "style":
            self._in_style = True
            self._style_buf = []
            return
        if t not in _ALLOWED_TAGS:
            return
        if t in ("html", "head", "body"):
            return
        if t in ("audio", "video"):
            self._media_stack.append(t)
        san_attrs = self._sanitize_attrs(t, attrs)
        attr_str = "".join(self._emit_attr_pair(k, v) for k, v in san_attrs)
        self._out.append(f"<{t}{attr_str}>")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = str(tag or "").strip().lower()
        if t in _VOID_SKIP_TAGS or t in _SKIP_SUBTREE_TAGS or self._skip_stack:
            return
        if t not in _ALLOWED_TAGS or t in ("html", "head", "body", "style"):
            return
        san_attrs = self._sanitize_attrs(t, attrs)
        attr_str = "".join(self._emit_attr_pair(k, v) for k, v in san_attrs)
        if t in _VOID_TAGS:
            self._out.append(f"<{t}{attr_str}>")
        else:
            self._out.append(f"<{t}{attr_str}></{t}>")

    def handle_endtag(self, tag: str) -> None:
        t = str(tag or "").strip().lower()
        if self._skip_stack:
            if t in self._skip_stack:
                while self._skip_stack:
                    popped = self._skip_stack.pop()
                    if popped == t:
                        break
            return
        if t == "style" and self._in_style:
            self._in_style = False
            clean_css = _sanitize_css_block("".join(self._style_buf))
            self._style_buf = []
            if clean_css:
                self._out.append(f"<style>{clean_css}</style>")
            return
        if t not in _ALLOWED_TAGS or t in ("html", "head", "body") or t in _VOID_TAGS:
            return
        if t in ("audio", "video") and self._media_stack and self._media_stack[-1] == t:
            self._media_stack.pop()
        self._out.append(f"</{t}>")

    def handle_data(self, data: str) -> None:
        if self._skip_stack:
            return
        if self._in_style:
            self._style_buf.append(data)
            return
        self._out.append(html.escape(data, quote=False))

    def handle_entityref(self, name: str) -> None:
        if self._skip_stack:
            return
        if self._in_style:
            self._style_buf.append(html.unescape(f"&{name};"))
            return
        self._out.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if self._skip_stack:
            return
        if self._in_style:
            self._style_buf.append(html.unescape(f"&#{name};"))
            return
        self._out.append(f"&#{name};")

    def handle_comment(self, data: str) -> None:
        return

    def render(self) -> str:
        if self._in_style and self._style_buf:
            clean_css = _sanitize_css_block("".join(self._style_buf))
            if clean_css:
                self._out.append(f"<style>{clean_css}</style>")
            self._in_style = False
            self._style_buf = []
        body_html = "".join(self._out)
        return (
            "<!doctype html>"
            '<html lang="zh-CN">'
            "<head>"
            '<meta charset="utf-8">'
            f"<style>{_BASE_PREVIEW_STYLE}</style>"
            "</head>"
            f"<body>{body_html}</body>"
            "</html>"
        )


def render_safe_html_preview(db, store_root: Path | str, aid: str) -> tuple[bytes, list[str]]:
    """Sanitize a registered HTML artifact and rewrite relative same-task media links."""
    root = Path(store_root)
    row, full = artifacts._resolve_artifact_file(db, root, aid)
    ext = Path(row["name"]).suffix.lower()
    if ext not in (".html", ".htm") and str(row["kind"] or "") != "html":
        raise Problem("该产物不是 HTML 文件，无法使用 HTML 安全预览", 400)
    size = int(full.stat().st_size)
    if size > MAX_HTML_PREVIEW_BYTES:
        raise Problem("HTML 文件超过 2MB 安全预览上限，请下载后在独立环境查看", 413)
    historic = str(row["rel_path"] or "").startswith(".veeco-history/")
    if historic:
        raw_bytes = artifacts._read_historical_bytes(row, full)
    else:
        with full.open("rb") as fp:
            raw_bytes = fp.read(MAX_HTML_PREVIEW_BYTES + 1)
        if len(raw_bytes) > MAX_HTML_PREVIEW_BYTES:
            raise Problem("HTML 文件超过 2MB 安全预览上限，请下载后在独立环境查看", 413)
    html_text = raw_bytes.decode("utf-8", "replace")
    task_id = str(row["task"])
    line_id = str(row["line"])
    resolved_media_ids: list[str] = []

    def _resolve_media(raw_rel: str, expected_kinds: tuple[str, ...]) -> str | None:
        try:
            res = artifacts.resolve_task_artifact_link(
                db,
                root,
                task_id=task_id,
                raw_path=raw_rel,
                source_artifact=aid,
                include_abs=False,
            )
        except Problem:
            return None
        art = res.get("artifact") if isinstance(res, dict) else None
        if not isinstance(art, dict):
            return None
        kind = str(art.get("kind") or "")
        if kind not in expected_kinds:
            return None
        target_id = str(art.get("id") or "")
        target_mime = str(art.get("mime") or "")
        if not target_id or not artifacts.is_inline_media_or_image_mime(target_mime):
            return None
        mt = mint_media_token(root, aid=target_id, line=line_id)
        if target_id not in resolved_media_ids:
            resolved_media_ids.append(target_id)
        return f"../{target_id}/raw?mt={mt}"

    parser = _SafeHtmlSanitizer(resolve_media_fn=_resolve_media)
    parser.feed(html_text)
    parser.close()
    return parser.render().encode("utf-8"), resolved_media_ids


class _ProxyMediaUrlRewriter(HTMLParser):
    """Air-side HTML rewriter appending `pmt` ONLY to verified media element src/poster attrs."""

    def __init__(self, *, store_root: Path | str, peer_id: str):
        super().__init__(convert_charrefs=False)
        self._store_root = store_root
        self._peer_id = peer_id
        self._out: list[str] = []

    def _rewrite_attr(self, tag: str, attr_name: str, val: str | None) -> str | None:
        if val is None:
            return None
        should_rewrite = (
            (attr_name == "src" and tag in ("img", "audio", "video", "source"))
            or (attr_name == "poster" and tag == "video")
        )
        if not should_rewrite:
            return val
        m = _PROXIED_MEDIA_SRC_RE.match(val.strip())
        if not m:
            return val
        target_aid, mini_mt = m.group(1), m.group(2)
        pmt = mint_proxy_media_token(
            self._store_root,
            peer_id=self._peer_id,
            aid=target_aid,
            mini_mt=mini_mt,
        )
        return f"../{target_aid}/raw?mt={mini_mt}&pmt={pmt}"

    def _render_attrs(self, tag: str, attrs: list[tuple[str, str | None]]) -> str:
        parts: list[str] = []
        for raw_k, raw_v in attrs:
            k = str(raw_k or "").strip().lower()
            v = self._rewrite_attr(tag, k, raw_v)
            if v is None:
                parts.append(f" {k}")
            else:
                parts.append(f' {k}="{html.escape(v, quote=True)}"')
        return "".join(parts)

    def handle_decl(self, decl: str) -> None:
        self._out.append(f"<!{decl}>")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = str(tag or "").strip().lower()
        self._out.append(f"<{t}{self._render_attrs(t, attrs)}>")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = str(tag or "").strip().lower()
        self._out.append(f"<{t}{self._render_attrs(t, attrs)}>")

    def handle_endtag(self, tag: str) -> None:
        t = str(tag or "").strip().lower()
        self._out.append(f"</{t}>")

    def handle_data(self, data: str) -> None:
        self._out.append(data)

    def handle_entityref(self, name: str) -> None:
        self._out.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        self._out.append(f"&#{name};")

    def handle_comment(self, data: str) -> None:
        return

    def render(self) -> str:
        return "".join(self._out)


def rewrite_proxied_html_preview(html_bytes: bytes, *, store_root: Path | str, peer_id: str) -> bytes:
    rewriter = _ProxyMediaUrlRewriter(store_root=store_root, peer_id=peer_id)
    rewriter.feed(html_bytes.decode("utf-8", "replace"))
    rewriter.close()
    return rewriter.render().encode("utf-8")


def build_html_preview_csp(handler_obj, store_root: Path | str, *, secure: bool) -> str:
    """Build strict sandbox CSP allowing embedded same-origin media tokens only."""
    origin = ""
    hdrs = getattr(handler_obj, "headers", None)
    is_relay = bool(hdrs and str(hdrs.get("X-Veeco-Remote-Relay") or "").strip() == "1")
    if is_relay:
        try:
            st = relay_client.get_relay_tunnel_status(Path(store_root))
            pub_url = str((st or {}).get("public_url") or "").strip()
            parts = urlsplit(pub_url)
            if parts.scheme in ("http", "https") and parts.netloc and _SAFE_HOST_RE.match(parts.netloc):
                origin = f"{parts.scheme}://{parts.netloc}"
        except Exception:
            origin = ""
    else:
        raw_host = str((hdrs.get("Host") if hdrs else "") or "").strip()
        if raw_host and _SAFE_HOST_RE.match(raw_host):
            scheme = "https" if secure else "http"
            origin = f"{scheme}://{raw_host}"
    if origin:
        return (
            f"sandbox; default-src 'none'; style-src 'unsafe-inline'; "
            f"img-src {origin}; media-src {origin}; "
            "script-src 'none'; connect-src 'none'; frame-src 'none'; "
            "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
        )
    return (
        "sandbox; default-src 'none'; style-src 'unsafe-inline'; "
        "script-src 'none'; connect-src 'none'; frame-src 'none'; "
        "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
    )
