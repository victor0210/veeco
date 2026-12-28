"""Persistent per-task artifact workspace, safe indexing, preview & raw serving."""
import csv
import hashlib
import io
import mimetypes
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile

from .store import Problem, event, now, one, rows, uid

SCHEMA = """
CREATE TABLE IF NOT EXISTS task_artifacts(
  id TEXT PRIMARY KEY,
  task TEXT NOT NULL REFERENCES tasks ON DELETE CASCADE,
  line TEXT NOT NULL REFERENCES lines,
  rel_path TEXT NOT NULL,
  name TEXT NOT NULL,
  mime TEXT NOT NULL,
  kind TEXT NOT NULL,
  size INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  stage INTEGER DEFAULT 0,
  round INTEGER DEFAULT 1,
  created INTEGER NOT NULL,
  updated INTEGER NOT NULL,
  UNIQUE(task, rel_path)
);
CREATE INDEX IF NOT EXISTS idx_task_artifacts_task ON task_artifacts(task, updated DESC);
CREATE INDEX IF NOT EXISTS idx_task_artifacts_line ON task_artifacts(line, updated DESC);
"""

MAX_SCAN_FILES = 100
MAX_SCAN_DEPTH = 4
MAX_HASH_BYTES = 50 * 1024 * 1024
MAX_PREVIEW_TEXT_BYTES = 131072
MAX_PREVIEW_ROWS = 200
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ALLOWED_ID_RE = re.compile(r"^[0-9a-f]{24}$")

_CODE_EXTS = frozenset({
    ".json", ".jsonl", ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx",
    ".css", ".html", ".htm", ".xml", ".yaml", ".yml", ".toml", ".sql",
    ".sh", ".zsh", ".bash", ".swift", ".rs", ".go", ".c", ".h", ".cpp",
    ".hpp", ".diff", ".patch", ".ini", ".conf",
})
_IMAGE_MIMES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}
_AUDIO_MIMES = {
    ".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
    ".ogg": "audio/ogg", ".oga": "audio/ogg", ".flac": "audio/flac",
    ".aac": "audio/aac",
}
def is_inline_audio_mime(mime):
    return mime in _AUDIO_MIMES.values()

_FORCE_ATTACHMENT_MIMES = frozenset({
    "text/html",
    "application/xhtml+xml",
    "image/svg+xml",
    "application/javascript",
    "text/javascript",
})
_INLINE_SAFE_MIMES = frozenset({
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
    "text/plain",
    "text/csv",
    "text/tab-separated-values",
    "text/markdown",
    "application/pdf",
})


def safe_segment(val: str, fallback: str = "item") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", str(val or "").strip()).strip("._-")
    return (cleaned[:80] if cleaned else fallback)


def artifacts_root(store_root: Path) -> Path:
    override = (os.getenv("APLIOT_ARTIFACTS_DIR") or "").strip()
    base = Path(override).expanduser() if override else (Path(store_root) / "artifacts")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    return base.resolve()


def task_workspace(store_root: Path, line: str, tid: str, *, create: bool = True) -> Path:
    root = artifacts_root(store_root)
    ws = root / safe_segment(line, "personal") / safe_segment(tid, "task")
    # Never allow a task/line symlink to redirect scans or uploads into another workspace.
    if ws.resolve() != ws or not ws.is_relative_to(root):
        raise Problem("任务产物目录无效", 403)
    if create:
        ws.mkdir(mode=0o700, parents=True, exist_ok=True)
    return ws


def classify_file(path: Path) -> tuple[str, str, bool]:
    ext = path.suffix.lower()
    if ext == ".csv":
        return ("text/csv", "table", True)
    if ext == ".tsv":
        return ("text/tab-separated-values", "table", True)
    if ext in (".md", ".markdown"):
        return ("text/markdown", "markdown", True)
    if ext in _IMAGE_MIMES:
        return (_IMAGE_MIMES[ext], "image", True)
    if ext in _AUDIO_MIMES:
        return (_AUDIO_MIMES[ext], "audio", True)
    if ext == ".svg":
        # Preview SVG strictly as source code and download with sandbox headers.
        return ("image/svg+xml", "code", True)
    if ext in _CODE_EXTS:
        guessed, _ = mimetypes.guess_type(path.name)
        mime = guessed or "text/plain"
        return (mime, "code", True)
    if ext in (".txt", ".log") or path.name.lower() == ".env.example":
        return ("text/plain", "text", True)
    guessed, _ = mimetypes.guess_type(path.name)
    return (guessed or "application/octet-stream", "file", False)


def _stream_sha256(path: Path, size: int) -> str:
    if size > MAX_HASH_BYTES:
        return f"sizecap-{size}"
    h = hashlib.sha256()
    with path.open("rb") as fp:
        while True:
            chunk = fp.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def is_progress_file(name: str) -> bool:
    name = name.lower()
    return name == "progress.json" or name.endswith(("-progress.json", "_progress.json", ".progress.json"))


def _should_ignore_name(name: str) -> bool:
    if not name or name.startswith(".") or name.startswith(".apliot_"):
        return True
    return name in ("__pycache__", "node_modules")


def _is_ignored_rel_path(rel_path: str) -> bool:
    """Ignore internal runtime-materialized directories such as AGY SDK's `skills/system/`."""
    norm = str(rel_path or "").replace("\\", "/").strip("/")
    if not norm:
        return True
    parts = norm.split("/")
    if any(_should_ignore_name(p) for p in parts):
        return True
    return len(parts) >= 2 and parts[0].lower() == "skills" and parts[1].lower() == "system"


def _format_row(row: dict, store_root: Path, *, include_abs: bool = True) -> dict:
    aid = row["id"]
    ws = task_workspace(store_root, row["line"], row["task"], create=False)
    full = (ws / row["rel_path"]).resolve()
    # Backward compatible: already indexed WAV/MP3 artifacts were generic files.
    audio_mime = _AUDIO_MIMES.get(Path(row["name"]).suffix.lower())
    kind = "audio" if audio_mime else row["kind"]
    previewable = kind in ("table", "markdown", "code", "text", "image", "audio")
    item = {
        "id": aid,
        "task": row["task"],
        "line": row["line"],
        "rel_path": row["rel_path"],
        "name": row["name"],
        "mime": audio_mime or row["mime"],
        "kind": kind,
        "size": int(row["size"] or 0),
        "sha256": row["sha256"],
        "stage": int(row.get("stage") or 0),
        "round": int(row.get("round") or 1),
        "created": int(row["created"] or 0),
        "updated": int(row["updated"] or 0),
        "previewable": previewable,
        "url": f"/api/artifact/{aid}/preview",
        "raw_url": f"/api/artifact/{aid}/raw",
        "download_url": f"/api/artifact/{aid}/raw?download=1",
    }
    if include_abs:
        item["abs_path"] = str(full)
    if "task_title" in row:
        item["task_title"] = row["task_title"]
    if "task_status" in row:
        item["task_status"] = row["task_status"]
    return item


def _version_path(item):
    return f".veeco-history/{item['id']}-{item['round']}-{item['sha256']}"


def _check_history_fingerprint(item, path=None, payload=None):
    """A historical artifact is immutable evidence, not merely a size match."""
    size = int(item["size"])
    expected = str(item["sha256"])
    if not re.fullmatch(r"[0-9a-f]{64}", expected) or size > MAX_HASH_BYTES:
        raise Problem("历史大文件仅有大小记录，缺少可验证 SHA-256；请显式核对原件后再继续", 409)
    try:
        if payload is not None:
            actual_size = len(payload)
            actual = hashlib.sha256(payload).hexdigest()
        elif path is not None:
            actual_size = path.stat().st_size
            if actual_size != size:
                raise Problem("历史产物大小已变化，请重新核对", 409)
            actual = _stream_sha256(path, actual_size)
        else:
            return
    except OSError as exc:
        raise Problem("历史产物文件不可读，请重新核对", 409) from exc
    if actual_size != size or actual != expected:
        raise Problem("历史产物 SHA-256 校验失败，请重新核对，未返回旧交付", 409)


def preserve_previous_round(workspace, items, round_no):
    """Snapshot before later work can overwrite a prior file, outside the store lock."""
    ws = Path(workspace).resolve()
    folder = ws / ".veeco-history"
    for item in items:
        if item["round"] >= round_no or item["rel_path"].startswith(".veeco-history/"):
            continue
        src = ws / item["rel_path"]
        if is_progress_file(src.name) or not src.is_file() or src.resolve() != src or not src.is_relative_to(ws):
            continue
        _check_history_fingerprint(item)
        folder.mkdir(mode=0o700, exist_ok=True)
        if folder.is_symlink() or folder.resolve() != folder:
            raise Problem("历史产物目录无效")
        dest = ws / _version_path(item)
        if dest.exists() or dest.is_symlink():
            if not dest.is_file() or dest.resolve() != dest:
                raise Problem("历史产物路径无效", 409)
            _check_history_fingerprint(item, path=dest)
            continue
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
            try:
                with src.open("rb") as source:
                    # The recorded byte count bounds reads even if the source grows.
                    remaining = int(item["size"]) + 1
                    while remaining:
                        chunk = source.read(min(65536, remaining))
                        if not chunk:
                            break
                        tmp.write(chunk)
                        remaining -= len(chunk)
                tmp.flush()
                _check_history_fingerprint(item, path=Path(tmp.name))
                os.replace(tmp.name, dest)
            finally:
                Path(tmp.name).unlink(missing_ok=True)


def _archive_previous(db, ws, item, round_no):
    rel = _version_path(item)
    dest = ws / rel
    if item["round"] >= round_no:
        return False
    if not dest.exists() and not dest.is_symlink():
        return False
    if dest.resolve() != dest or not dest.is_file():
        raise Problem("历史产物路径无效", 409)
    _check_history_fingerprint(item, path=dest)
    db.execute("UPDATE task_artifacts SET rel_path=? WHERE id=?", (rel,item["id"]))
    return True


def scan_and_sync_artifacts(
    db,
    store_root: Path,
    line: str,
    tid: str,
    *,
    stage: int = 0,
    round_no: int = 1,
    include_abs: bool = True,
) -> list[dict]:
    """Scan a task's persistent workspace directory and synchronize its DB index."""
    ws = task_workspace(store_root, line, tid, create=False)
    existing = {
        r["rel_path"]: r
        for r in rows(db, "SELECT * FROM task_artifacts WHERE task=?", (tid,))
    }
    found: dict[str, Path] = {}
    # Do not let a directory full of results hide a later heartbeat. Bound the
    # extra traversal, retain the existing file/hash budget and all path checks.
    extra_dirs = 0
    progress: dict[str, Path] = {}
    if ws.is_dir():
        for cur_dir, dirnames, filenames in os.walk(ws, topdown=True, followlinks=False):
            if len(found) >= MAX_SCAN_FILES:
                extra_dirs += 1
                if extra_dirs > 64:
                    break
            cur_path = Path(cur_dir)
            try:
                rel_dir = cur_path.relative_to(ws)
                depth = len(rel_dir.parts)
            except ValueError:
                dirnames[:] = []
                continue
            if depth >= MAX_SCAN_DEPTH:
                dirnames[:] = []
            else:
                kept_dirs = []
                for dname in sorted(dirnames):
                    if _should_ignore_name(dname):
                        continue
                    cand_dir = cur_path / dname
                    if cand_dir.is_symlink():
                        continue
                    try:
                        if cand_dir.resolve().is_relative_to(ws):
                            kept_dirs.append(dname)
                    except OSError:
                        continue
                dirnames[:] = kept_dirs

            for fname in sorted(filenames):
                if len(found) >= MAX_SCAN_FILES and not is_progress_file(fname):
                    continue
                if _should_ignore_name(fname):
                    continue
                fpath = cur_path / fname
                if fpath.is_symlink():
                    continue
                try:
                    resolved = fpath.resolve()
                except OSError:
                    continue
                if not resolved.is_relative_to(ws) or not resolved.is_file():
                    continue
                rel = resolved.relative_to(ws).as_posix()
                if _is_ignored_rel_path(rel):
                    continue
                if is_progress_file(fname) and len(progress) < MAX_SCAN_FILES:
                    progress[rel] = resolved
                if len(found) < MAX_SCAN_FILES:
                    found[rel] = resolved
            if len(progress) >= MAX_SCAN_FILES:
                break
    if progress:
        found = dict(list({**progress, **found}.items())[:MAX_SCAN_FILES])

    for rel, old_row in existing.items():
        if rel.startswith(".veeco-history/"):
            continue
        if rel not in found and not _archive_previous(db, ws, old_row, round_no):
            db.execute("DELETE FROM task_artifacts WHERE id=?", (old_row["id"],))

    stamp = now()
    for rel, fpath in sorted(found.items()):
        try:
            st = fpath.stat()
        except OSError:
            continue
        size = int(st.st_size)
        mime, kind, _ = classify_file(fpath)
        old = existing.get(rel)
        try:
            sha = _stream_sha256(fpath, size)
        except OSError:
            continue
        if old:
            unchanged = (
                old["sha256"] == sha
                and not (sha.startswith("sizecap-") and old["round"] < round_no)
                and int(old["size"]) == size
                and old["mime"] == mime
                and old["kind"] == kind
            )
            if not unchanged and _archive_previous(db, ws, old, round_no):
                old = None
        if old:
            db.execute(
                """UPDATE task_artifacts
                   SET name=?, mime=?, kind=?, size=?, sha256=?, stage=?, round=?, updated=?
                   WHERE id=?""",
                (
                    fpath.name,
                    mime,
                    kind,
                    size,
                    sha,
                    int(old["stage"]) if unchanged else int(stage),
                    int(old["round"]) if unchanged else int(round_no),
                    int(old["updated"]) if unchanged else stamp,
                    old["id"],
                ),
            )
        else:
            aid = uid()
            db.execute(
                """INSERT INTO task_artifacts(id,task,line,rel_path,name,mime,kind,size,sha256,stage,round,created,updated)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (aid, tid, line, rel, fpath.name, mime, kind, size, sha, int(stage), int(round_no), stamp, stamp),
            )

    synced = rows(
        db,
        "SELECT * FROM task_artifacts WHERE task=? ORDER BY updated DESC, name ASC",
        (tid,),
    )
    return [_format_row(r, store_root, include_abs=include_abs) for r in synced]


def list_task_artifacts(db, store_root: Path, tid: str, *, include_abs: bool = True) -> list[dict]:
    t_row = db.execute("SELECT id,line,stage FROM tasks WHERE id=?", (tid,)).fetchone()
    if not t_row:
        raise Problem("任务不存在", 404)
    line = t_row["line"]
    ws = task_workspace(store_root, line, tid, create=False)
    indexed = rows(
        db,
        "SELECT * FROM task_artifacts WHERE task=? ORDER BY updated DESC, name ASC",
        (tid,),
    )
    if not indexed and ws.is_dir():
        has_any = any(not _should_ignore_name(p.name) for p in ws.iterdir())
        if has_any:
            round_no = max(1, db.execute("SELECT count(*) FROM events WHERE task=? AND kind='turn_user'", (tid,)).fetchone()[0])
            return scan_and_sync_artifacts(
                db, store_root, line, tid, stage=int(t_row["stage"] or 0), round_no=round_no, include_abs=include_abs
            )
    valid = []
    for r in indexed:
        if _is_ignored_rel_path(r["rel_path"]) and not r["rel_path"].startswith(".veeco-history/"):
            continue
        full = (ws / r["rel_path"]).resolve()
        if full == ws / r["rel_path"] and full.is_relative_to(ws) and full.is_file():
            valid.append(_format_row(r, store_root, include_abs=include_abs))
    return valid


def list_workspace_artifacts(
    db,
    store_root: Path,
    *,
    line: str = "",
    query: str = "",
    limit: int = 120,
    include_abs: bool = True,
) -> list[dict]:
    sql = """SELECT a.*, c.title AS task_title, t.status AS task_status
             FROM task_artifacts a
             JOIN tasks t ON t.id = a.task
             JOIN candidates c ON c.id = a.task
             WHERE (? = '' OR a.line = ?)
             ORDER BY a.updated DESC, a.name ASC
             LIMIT ?"""
    clean_line = str(line or "").strip()
    q = str(query or "").strip().lower()
    raw_rows = rows(db, sql, (clean_line, clean_line, max(1, min(300, int(limit or 120)))))
    out = []
    for r in raw_rows:
        if _is_ignored_rel_path(r["rel_path"]) and not r["rel_path"].startswith(".veeco-history/"):
            continue
        if q and q not in r["name"].lower() and q not in (r.get("task_title") or "").lower() and q not in r["rel_path"].lower():
            continue
        ws = task_workspace(store_root, r["line"], r["task"], create=False)
        full = (ws / r["rel_path"]).resolve()
        if full == ws / r["rel_path"] and full.is_relative_to(ws) and full.is_file():
            out.append(_format_row(r, store_root, include_abs=include_abs))
    return out


def artifacts_count_map(db) -> dict[str, int]:
    return {
        r["task"]: int(r["cnt"] or 0)
        for r in rows(
            db,
            "SELECT task, count(*) AS cnt FROM task_artifacts WHERE lower(rel_path) NOT LIKE 'skills/system/%' AND lower(rel_path) != 'skills/system' GROUP BY task",
        )
    }


def _resolve_artifact_file(db, store_root: Path, aid: str) -> tuple[dict, Path]:
    if not ALLOWED_ID_RE.match(str(aid or "")):
        raise Problem("产物编号无效", 404)
    row = one(
        db,
        """SELECT a.*, c.title AS task_title, t.status AS task_status
           FROM task_artifacts a
           JOIN tasks t ON t.id = a.task
           JOIN candidates c ON c.id = a.task
           WHERE a.id=?""",
        (aid,),
    )
    root = artifacts_root(store_root)
    ws = task_workspace(store_root, row["line"], row["task"], create=False)
    full = (ws / row["rel_path"]).resolve()
    if full != ws / row["rel_path"] or not full.is_relative_to(ws) or not full.is_relative_to(root) or full.is_symlink() or not full.is_file():
        raise Problem("产物文件不存在或已被清理", 404)
    if row["rel_path"].startswith(".veeco-history/"):
        _check_history_fingerprint(row, path=full)
    return row, full


def _read_historical_bytes(row, full):
    # Read exactly the verified bounded snapshot; never return a different same-size file.
    with full.open("rb") as fp:
        data = fp.read(int(row["size"]) + 1)
    _check_history_fingerprint(row, payload=data)
    return data


def preview_artifact(db, store_root: Path, aid: str, *, include_abs: bool = True) -> dict:
    row, full = _resolve_artifact_file(db, store_root, aid)
    meta = _format_row(row, store_root, include_abs=include_abs)
    kind = meta["kind"]
    if kind in ("image", "audio"):
        return {"meta": meta, "kind": kind, "url": f"/api/artifact/{aid}/raw"}
    historic = row["rel_path"].startswith(".veeco-history/")
    if kind == "table":
        if historic:
            raw = _read_historical_bytes(row, full)[:MAX_PREVIEW_TEXT_BYTES * 2]
        else:
            with full.open("rb") as fp:
                raw = fp.read(MAX_PREVIEW_TEXT_BYTES * 2)
        text = raw.decode("utf-8-sig", "replace")
        delim = "\t" if Path(row["name"]).suffix.lower() == ".tsv" else ","
        parsed = list(csv.reader(io.StringIO(text), delimiter=delim))
        headers = parsed[0] if parsed else []
        data_rows = parsed[1 : MAX_PREVIEW_ROWS + 1] if len(parsed) > 1 else []
        total_rows = max(0, len(parsed) - 1) if parsed else 0
        truncated = (len(parsed) - 1 > MAX_PREVIEW_ROWS) or (full.stat().st_size > MAX_PREVIEW_TEXT_BYTES * 2)
        return {
            "meta": meta,
            "kind": "table",
            "headers": headers,
            "rows": data_rows,
            "total_rows": total_rows,
            "truncated": truncated,
        }
    if kind in ("markdown", "code", "text"):
        size = full.stat().st_size
        if historic:
            raw = _read_historical_bytes(row, full)[:MAX_PREVIEW_TEXT_BYTES]
        else:
            with full.open("rb") as fp:
                raw = fp.read(MAX_PREVIEW_TEXT_BYTES)
        return {
            "meta": meta,
            "kind": kind,
            "content": raw.decode("utf-8", "replace"),
            "truncated": size > MAX_PREVIEW_TEXT_BYTES,
            "ext": Path(row["name"]).suffix.lower().lstrip("."),
        }
    return {
        "meta": meta,
        "kind": "binary",
        "download_url": f"/api/artifact/{aid}/raw?download=1",
    }


def load_artifact_file_info(db, store_root: Path, aid: str, *, include_integrity=False):
    row, full = _resolve_artifact_file(db, store_root, aid)
    mime = _AUDIO_MIMES.get(Path(row["name"]).suffix.lower()) or str(row["mime"] or "application/octet-stream")
    force_attachment = (mime in _FORCE_ATTACHMENT_MIMES) or (mime not in _INLINE_SAFE_MIMES and not is_inline_audio_mime(mime))
    result = (full, mime, row["name"], force_attachment)
    if include_integrity:
        return (*result, row if row["rel_path"].startswith(".veeco-history/") else None)
    return result


def read_artifact_response(path, integrity):
    return _read_historical_bytes(integrity, path) if integrity is not None else path.read_bytes()


def load_raw_artifact(db, store_root: Path, aid: str) -> tuple[bytes, str, str, bool]:
    full, mime, fname, force_attachment, integrity = load_artifact_file_info(db, store_root, aid, include_integrity=True)
    return read_artifact_response(full, integrity), mime, fname, force_attachment


def _clean_filename(filename: str) -> str:
    raw = Path(str(filename or "").replace("\x00", "")).name.strip()
    raw = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", raw).lstrip(".")
    if not raw:
        raise Problem("请提供有效的文件名")
    return raw[:120]


def save_user_artifact(db, store_root: Path, tid: str, filename: str, raw_bytes: bytes, *, include_abs: bool = True) -> dict:
    t = one(db, "SELECT id,line,stage FROM tasks WHERE id=?", (tid,))
    if not isinstance(raw_bytes, (bytes, bytearray)) or not (1 <= len(raw_bytes) <= MAX_UPLOAD_BYTES):
        raise Problem("文件大小须在 1B 到 10MB 之间")
    clean_name = _clean_filename(filename)
    ws = task_workspace(store_root, t["line"], tid, create=True)
    dest = ws / clean_name
    if dest.resolve() != dest or not dest.is_relative_to(ws):
        raise Problem("非法文件路径")
    fd, tmp_name = tempfile.mkstemp(prefix=".apliot_up_", dir=str(ws))
    try:
        with os.fdopen(fd, "wb") as fp:
            fp.write(bytes(raw_bytes))
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, dest)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    round_no = max(1, db.execute("SELECT count(*) FROM events WHERE task=? AND kind='turn_user'", (tid,)).fetchone()[0])
    items = scan_and_sync_artifacts(
        db,
        store_root,
        t["line"],
        tid,
        stage=int(t["stage"] or 0),
        round_no=round_no,
        include_abs=include_abs,
    )
    event(db, tid, "artifact", f"已上传任务文件 {clean_name}（{len(raw_bytes)} B）")
    db.execute("UPDATE tasks SET updated=? WHERE id=?", (now(), tid))
    match = next((it for it in items if it["rel_path"] == clean_name), None)
    if not match:
        raise Problem("文件索引失败", 500)
    return match


def delete_artifact(db, store_root: Path, aid: str) -> dict:
    row, full = _resolve_artifact_file(db, store_root, aid)
    try:
        full.unlink()
    except FileNotFoundError:
        pass
    db.execute("DELETE FROM task_artifacts WHERE id=?", (aid,))
    event(db, row["task"], "artifact_delete", f"已删除产物 {row['rel_path']}")
    db.execute("UPDATE tasks SET updated=? WHERE id=?", (now(), row["task"]))
    return {"id": aid, "task": row["task"], "deleted": True}
