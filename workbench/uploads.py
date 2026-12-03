"""Validated image and file attachments scoped by org line, stored safely under workspace root."""
import base64
import binascii
import json
import mimetypes
import os
from pathlib import Path
import re
import sqlite3
import tempfile

from .store import Problem, field, now, one, pack, rows, uid

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENTS = 4
ALLOWED_ID_RE = re.compile(r"^[0-9a-f]{24}$")
ALLOWED_FILE_EXTS = frozenset({
    ".pdf", ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".jsonl",
    ".yaml", ".yml", ".xml", ".toml", ".ini", ".conf", ".log", ".diff", ".patch",
    ".sql", ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".css", ".scss",
    ".html", ".htm", ".sh", ".bash", ".zsh", ".go", ".rs", ".java", ".kt",
    ".swift", ".c", ".h", ".cpp", ".hpp", ".rb", ".php", ".r", ".ipynb",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".rtf", ".zip", ".tar", ".gz",
})
_INLINE_SAFE_IMAGE_MIMES = frozenset({"image/png", "image/jpeg", "image/webp", "image/gif"})


def detect_image_magic(raw: bytes):
    """Return (mime, extension) for PNG/JPEG/GIF/WEBP magic bytes, else None."""
    if len(raw) < 12:
        return None
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return ("image/png", ".png")
    if raw.startswith(b"\xff\xd8\xff"):
        return ("image/jpeg", ".jpg")
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return ("image/gif", ".gif")
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return ("image/webp", ".webp")
    return None


def _infer_kind(item: dict) -> str:
    explicit = str(item.get("kind") or "").strip().lower()
    if explicit in ("image", "file"):
        return explicit
    return "image" if str(item.get("mime") or "").lower().startswith("image/") else "file"


def _strip_public(item):
    out = {k: item[k] for k in ("id", "filename", "mime", "size", "url") if k in item}
    out["kind"] = _infer_kind(item)
    return out


def _safe_file_type(filename: str) -> tuple[str, str] | None:
    ext = Path(str(filename or "")).suffix.lower()
    if ext not in ALLOWED_FILE_EXTS:
        return None
    if ext == ".md" or ext == ".markdown":
        return ("text/markdown", ext)
    if ext == ".csv":
        return ("text/csv", ext)
    if ext == ".tsv":
        return ("text/tab-separated-values", ext)
    if ext == ".pdf":
        return ("application/pdf", ext)
    guessed, _ = mimetypes.guess_type("file" + ext)
    mime = guessed or "application/octet-stream"
    if mime in ("text/html", "application/xhtml+xml", "application/javascript", "text/javascript"):
        mime = "text/plain"
    return (mime, ext)


def save_upload_bytes(
    db,
    root: Path,
    line: str,
    raw: bytes,
    filename: str = "",
    *,
    allow_file: bool = False,
) -> dict:
    """Validate raw image/file bytes, write safely under line-scoped uploads/, and record metadata."""
    clean_line = str(line or "").strip()
    if not clean_line or len(clean_line) > 64:
        raise Problem("请选择所属组织线")
    one(db, "SELECT id FROM lines WHERE id=?", (clean_line,))
    max_bytes = MAX_FILE_BYTES if allow_file else MAX_IMAGE_BYTES
    if not isinstance(raw, (bytes, bytearray)) or not (1 <= len(raw) <= max_bytes):
        limit_mb = max_bytes // (1024 * 1024)
        raise Problem(f"{'文件' if allow_file else '图片'}大小须在 1B 到 {limit_mb}MB 之间")
    raw_bytes = bytes(raw)
    img_kind = detect_image_magic(raw_bytes)
    att_kind = "image"
    if img_kind:
        if len(raw_bytes) > MAX_IMAGE_BYTES:
            raise Problem("图片大小须在 1B 到 5MB 之间")
        mime, ext = img_kind
    elif allow_file:
        file_type = _safe_file_type(filename)
        if not file_type:
            raise Problem("仅支持 PNG / JPG / WEBP / GIF 图片及常见文档/代码附件")
        mime, ext = file_type
        att_kind = "file"
    else:
        raise Problem("仅支持 PNG / JPG / WEBP / GIF 图片")
    name_raw = Path(str(filename or "")).name.strip()[:80]
    safe_name = name_raw or (f"image{ext}" if att_kind == "image" else f"file{ext}")

    up_dir = Path(root) / "uploads"
    up_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    aid = uid()
    rel = f"uploads/{aid}{ext}"
    dest = up_dir / f"{aid}{ext}"
    fd, tmp_name = tempfile.mkstemp(prefix=".up-", dir=str(up_dir))
    try:
        with os.fdopen(fd, "wb") as fp:
            fp.write(raw_bytes)
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, dest)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    meta = {
        "id": aid,
        "line": clean_line,
        "filename": safe_name,
        "mime": mime,
        "kind": att_kind,
        "size": len(raw_bytes),
        "ext": ext,
        "rel": rel,
        "created": now(),
    }
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (f"upload:{aid}", pack(meta)))
    return {
        "id": aid,
        "line": clean_line,
        "filename": safe_name,
        "mime": mime,
        "kind": att_kind,
        "size": len(raw_bytes),
        "url": f"/api/office/upload/{aid}",
    }


def save_upload(db, root: Path, data: dict) -> dict:
    """Validate base64 image or file payload, write safely under uploads/, and record metadata."""
    line = field(data, "line", 64)
    allow_file = str(data.get("kind") or "").strip().lower() == "file"
    raw_b64 = str(data.get("data_base64") or "").strip()
    if raw_b64.lower().startswith("data:") and "," in raw_b64:
        raw_b64 = raw_b64.split(",", 1)[1].strip()
    b64_limit = 14_000_000 if allow_file else 7_200_000
    if not raw_b64 or len(raw_b64) > b64_limit:
        raise Problem("请提供有效的文件内容（最大 10MB）" if allow_file else "请提供有效的图片内容（最大 5MB）")
    try:
        raw = base64.b64decode(raw_b64, validate=True)
    except (ValueError, binascii.Error):
        raise Problem("附件数据编码无效")
    return save_upload_bytes(db, root, line, raw, str(data.get("filename") or ""), allow_file=allow_file)


def is_inline_safe_upload(meta: dict) -> bool:
    return _infer_kind(meta) == "image" and str(meta.get("mime") or "").lower() in _INLINE_SAFE_IMAGE_MIMES


def load_upload(db, root: Path, aid: str):
    """Load an uploaded image binary after verifying ID format, metadata, and root containment."""
    if not ALLOWED_ID_RE.match(aid or ""):
        raise Problem("附件不存在", 404)
    row = db.execute("SELECT value FROM meta WHERE key=?", (f"upload:{aid}",)).fetchone()
    if not row:
        raise Problem("附件不存在", 404)
    meta = json.loads(row["value"] if isinstance(row, sqlite3.Row) else row[0])
    up_root = (Path(root) / "uploads").resolve()
    full = (Path(root) / meta["rel"]).resolve()
    if not full.is_relative_to(up_root) or not full.is_file():
        raise Problem("附件不存在", 404)
    return full.read_bytes(), meta["mime"], meta


MAX_TASK_ATTACHMENTS = 8


def _resolve_upload_items(db, line: str, attachment_ids, *, allow_any_line: bool = False) -> list[dict]:
    if not attachment_ids:
        return []
    if not isinstance(attachment_ids, list):
        raise Problem("附件列表格式无效")
    uniq = []
    for raw_id in attachment_ids:
        aid = str(raw_id or "").strip()
        if aid and aid not in uniq:
            uniq.append(aid)
    if len(uniq) > MAX_ATTACHMENTS:
        raise Problem(f"单次最多附带 {MAX_ATTACHMENTS} 张图片")
    items = []
    for aid in uniq:
        if not ALLOWED_ID_RE.match(aid):
            raise Problem("附件编号无效")
        row = db.execute("SELECT value FROM meta WHERE key=?", (f"upload:{aid}",)).fetchone()
        if not row:
            raise Problem("所选图片附件不存在")
        meta = json.loads(row["value"] if isinstance(row, sqlite3.Row) else row[0])
        if not allow_any_line and meta.get("line") != line:
            raise Problem("附件不属于当前组织线", 403)
        items.append({
            "id": aid,
            "filename": meta["filename"],
            "mime": meta["mime"],
            "kind": _infer_kind(meta),
            "size": meta["size"],
            "url": f"/api/office/upload/{aid}",
            "rel": meta["rel"],
        })
    return items


def resolve_chat_attachments(db, line: str, attachment_ids, root: Path | None = None) -> tuple[list[dict], list[dict]]:
    """Resolve uploads for an Agent chat turn (strictly line-scoped when thread has a line)."""
    clean_line = str(line or "").strip()
    items = _resolve_upload_items(db, clean_line, attachment_ids, allow_any_line=(clean_line == ""))
    if not items:
        return [], []
    public_items = [_strip_public(it) for it in items]
    resolved_items = []
    base = Path(root).resolve() if root else None
    up_root = (base / "uploads").resolve() if base else None
    for it in items:
        pub = _strip_public(it)
        if base and up_root and isinstance(it.get("rel"), str):
            full = (base / it["rel"]).resolve()
            if full.is_relative_to(up_root) and full.is_file():
                pub = {**pub, "path": str(full)}
        resolved_items.append(pub)
    return public_items, resolved_items


def bind_message_attachments(db, prefix: str, item_id: str | int, public_items: list[dict]) -> list[dict]:
    """Persist public attachment list for a message/event ID in meta without schema migration."""
    if not public_items or item_id is None or str(item_id).strip() == "":
        return []
    clean = [_strip_public(it) for it in public_items if isinstance(it, dict) and it.get("id")]
    if not clean:
        return []
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (f"{prefix}:{item_id}", pack(clean)))
    return clean


def message_attachments_map(db, prefix: str, item_ids) -> dict[str, list[dict]]:
    """Load public attachment lists keyed by string item ID."""
    ids = [str(x).strip() for x in (item_ids or []) if x is not None and str(x).strip() != ""]
    if not ids:
        return {}
    keys = [f"{prefix}:{x}" for x in ids]
    placeholders = ",".join("?" for _ in keys)
    out: dict[str, list[dict]] = {}
    for row in rows(db, f"SELECT key, value FROM meta WHERE key IN ({placeholders})", tuple(keys)):
        k = row["key"].split(":", 1)[1]
        try:
            items = json.loads(row["value"] or "[]")
        except ValueError:
            items = []
        if isinstance(items, list) and items:
            out[k] = [_strip_public(it) for it in items if isinstance(it, dict)]
    return out


def bind_attachments(db, cid: str, line: str, attachment_ids) -> list[dict]:
    """Bind up to MAX_ATTACHMENTS line-scoped uploads to candidate/task ID."""
    items = _resolve_upload_items(db, line, attachment_ids)
    if not items:
        return []
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (f"cand_attachments:{cid}", pack(items)))
    return [_strip_public(it) for it in items]


def append_attachments(db, cid: str, line: str, attachment_ids) -> list[dict]:
    """Append up to MAX_ATTACHMENTS uploads onto an existing task across turns (keeps latest 8)."""
    added = _resolve_upload_items(db, line, attachment_ids)
    if not added:
        return []
    row = db.execute("SELECT value FROM meta WHERE key=?", (f"cand_attachments:{cid}",)).fetchone()
    existing = []
    if row:
        try:
            raw = json.loads(row["value"] if isinstance(row, sqlite3.Row) else row[0])
            if isinstance(raw, list):
                existing = [it for it in raw if isinstance(it, dict) and it.get("id")]
        except ValueError:
            existing = []
    added_ids = {it["id"] for it in added}
    merged = [it for it in existing if it.get("id") not in added_ids] + added
    merged = merged[-MAX_TASK_ATTACHMENTS:]
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (f"cand_attachments:{cid}", pack(merged)))
    return [_strip_public(it) for it in added]


def attachments_map(db) -> dict[str, list[dict]]:
    """Return {task_or_candidate_id: [public_attachment_dicts]} for snapshot/task APIs."""
    out = {}
    for row in rows(db, "SELECT key, value FROM meta WHERE key LIKE 'cand_attachments:%'"):
        cid = row["key"].split(":", 1)[1]
        try:
            items = json.loads(row["value"] or "[]")
        except ValueError:
            items = []
        if isinstance(items, list) and items:
            out[cid] = [_strip_public(it) for it in items if isinstance(it, dict)]
    return out


def resolved_attachments(
    db,
    cid: str,
    root: Path | None = None,
    *,
    allow_ids: set[str] | list[str] | None = None,
) -> list[dict]:
    """Resolve attachment paths on disk for agent execution."""
    if allow_ids is not None:
        wanted = {str(x or "").strip() for x in allow_ids if str(x or "").strip()}
        if not wanted:
            return []
    else:
        wanted = None
    row = db.execute("SELECT value FROM meta WHERE key=?", (f"cand_attachments:{cid}",)).fetchone()
    if not row:
        return []
    base = Path(root).resolve() if root else None
    if base is None:
        dblist = db.execute("PRAGMA database_list").fetchone()
        db_file = dblist["file"] if isinstance(dblist, sqlite3.Row) else dblist[2]
        if db_file and db_file != ":memory:":
            base = Path(db_file).resolve().parent
    if base is None:
        return []
    up_root = (base / "uploads").resolve()
    try:
        items = json.loads(row["value"] if isinstance(row, sqlite3.Row) else row[0])
    except ValueError:
        return []
    resolved = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        if wanted is not None and str(it.get("id") or "").strip() not in wanted:
            continue
        rel = it.get("rel")
        if not isinstance(rel, str):
            continue
        full = (base / rel).resolve()
        if full.is_relative_to(up_root) and full.is_file():
            resolved.append({**_strip_public(it), "path": str(full)})
    return resolved[-MAX_ATTACHMENTS:]
