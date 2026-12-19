"""Validated image, video, and file attachments scoped by org line, stored safely under workspace root."""
import base64
import binascii
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import unquote, urlparse

from .store import Problem, field, now, one, pack, rows, uid

MAX_IMAGE_BYTES = 25 * 1024 * 1024
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_VIDEO_BYTES = 120 * 1024 * 1024
MAX_ATTACHMENTS = 12
ALLOWED_ID_RE = re.compile(r"^[0-9a-f]{24}$")
ALLOWED_VIDEO_EXTS = frozenset({".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".ogv"})
ALLOWED_FILE_EXTS = frozenset({
    ".pdf", ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".jsonl",
    ".yaml", ".yml", ".xml", ".toml", ".ini", ".conf", ".log", ".diff", ".patch",
    ".sql", ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".css", ".scss",
    ".html", ".htm", ".sh", ".bash", ".zsh", ".go", ".rs", ".java", ".kt",
    ".swift", ".c", ".h", ".cpp", ".hpp", ".rb", ".php", ".r", ".ipynb",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".rtf", ".zip", ".tar", ".gz",
})
_INLINE_SAFE_IMAGE_MIMES = frozenset({"image/png", "image/jpeg", "image/webp", "image/gif"})
_THUMBNAILABLE_IMAGE_MIMES = frozenset({"image/png", "image/jpeg", "image/webp", "image/bmp", "image/tiff"})
THUMB_WIDTH_BUCKETS = (160, 320, 640, 1280, 1600)
_THUMB_CACHE_KEY_RE = re.compile(r"^[0-9a-zA-Z_-]{6,64}$")
_THUMB_LOCKS_GUARD = threading.Lock()
_THUMB_LOCKS: dict[str, threading.Lock] = {}
_THUMB_MAX_FILES = 600


def normalize_thumb_width(raw) -> int:
    """Snap a requested ?w= pixel width to a discrete safe bucket, or 0 for original."""
    if raw is None or raw == "":
        return 0
    try:
        val = int(str(raw).strip())
    except (ValueError, TypeError):
        return 0
    if val <= 0:
        return 0
    for bucket in THUMB_WIDTH_BUCKETS:
        if val <= bucket:
            return bucket
    return THUMB_WIDTH_BUCKETS[-1]


def _get_thumb_lock(lock_key: str) -> threading.Lock:
    with _THUMB_LOCKS_GUARD:
        lk = _THUMB_LOCKS.get(lock_key)
        if lk is None:
            if len(_THUMB_LOCKS) > 512:
                _THUMB_LOCKS.clear()
            lk = threading.Lock()
            _THUMB_LOCKS[lock_key] = lk
        return lk


def _prune_thumb_dir_if_needed(cache_dir: Path) -> None:
    try:
        entries = [p for p in cache_dir.iterdir() if p.is_file() and p.suffix == ".jpg"]
        if len(entries) <= _THUMB_MAX_FILES:
            return
        entries.sort(key=lambda p: p.stat().st_mtime)
        drop_cnt = max(1, len(entries) // 5)
        for p in entries[:drop_cnt]:
            try:
                p.unlink()
            except OSError:
                pass
    except OSError:
        pass


def get_or_create_image_thumbnail(
    src_path: Path,
    mime: str,
    cache_dir: Path,
    cache_key: str,
    max_width: int,
) -> tuple[Path, str]:
    """Return a disk-cached JPEG thumbnail (path, mime) for static raster images, or (src_path, mime)."""
    bucket = normalize_thumb_width(max_width)
    clean_mime = str(mime or "").lower().split(";", 1)[0].strip()
    if bucket <= 0 or clean_mime not in _THUMBNAILABLE_IMAGE_MIMES:
        return src_path, mime
    clean_key = re.sub(r"[^0-9a-zA-Z_-]", "", str(cache_key or ""))[:48]
    if not _THUMB_CACHE_KEY_RE.match(clean_key):
        return src_path, mime
    try:
        src_stat = src_path.stat()
    except OSError:
        return src_path, mime
    if src_stat.st_size <= 0 or src_stat.st_size > MAX_IMAGE_BYTES:
        return src_path, mime
    # Tiny already-compressed images don't benefit from re-encoding.
    if clean_mime in ("image/jpeg", "image/webp") and src_stat.st_size <= 48 * 1024 and bucket >= 640:
        return src_path, mime

    cache_root = cache_dir.resolve()
    thumb_path = (cache_root / f"{clean_key}_w{bucket}.jpg").resolve()
    if not thumb_path.is_relative_to(cache_root):
        return src_path, mime

    try:
        t_stat = thumb_path.stat()
        if t_stat.st_size > 0 and t_stat.st_mtime >= src_stat.st_mtime:
            return thumb_path, "image/jpeg"
    except OSError:
        pass

    lk = _get_thumb_lock(f"{clean_key}:{bucket}")
    with lk:
        try:
            t_stat = thumb_path.stat()
            if t_stat.st_size > 0 and t_stat.st_mtime >= src_stat.st_mtime:
                return thumb_path, "image/jpeg"
        except OSError:
            pass

        try:
            cache_root.mkdir(parents=True, exist_ok=True)
            os.chmod(cache_root, 0o700)
        except OSError:
            return src_path, mime

        tmp_path = cache_root / f".{clean_key}_w{bucket}.{os.getpid()}.{threading.get_ident()}.tmp"
        generated = False
        quality = 80 if bucket <= 640 else 84

        try:
            from PIL import Image, ImageOps

            with Image.open(src_path) as im:
                im = ImageOps.exif_transpose(im)
                orig_w, orig_h = im.size
                if clean_mime in ("image/jpeg", "image/webp") and orig_w <= bucket and src_stat.st_size <= 90 * 1024:
                    return src_path, mime
                max_h = bucket * 2 if bucket <= 640 else int(bucket * 2.5)
                if orig_w > bucket or orig_h > max_h:
                    im.thumbnail((bucket, max_h), Image.Resampling.LANCZOS)
                if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                    rgba = im.convert("RGBA")
                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.split()[-1])
                    out_im = bg
                elif im.mode != "RGB":
                    out_im = im.convert("RGB")
                else:
                    out_im = im
                out_im.save(
                    tmp_path,
                    format="JPEG",
                    quality=quality,
                    optimize=True,
                    progressive=True,
                )
                generated = tmp_path.is_file() and tmp_path.stat().st_size > 0
        except Exception:
            generated = False

        if not generated:
            sips_bin = shutil.which("sips")
            if sips_bin:
                try:
                    proc = subprocess.run(
                        [
                            sips_bin,
                            "-Z", str(bucket),
                            "-s", "format", "jpeg",
                            "-s", "formatOptions", str(quality),
                            str(src_path),
                            "--out", str(tmp_path),
                        ],
                        capture_output=True,
                        timeout=8,
                        check=False,
                    )
                    generated = proc.returncode == 0 and tmp_path.is_file() and tmp_path.stat().st_size > 0
                except Exception:
                    generated = False

        if not generated:
            try:
                tmp_path.unlink()
            except OSError:
                pass
            return src_path, mime

        try:
            thumb_size = tmp_path.stat().st_size
            # Never serve a larger thumbnail than the original image.
            if thumb_size >= src_stat.st_size:
                tmp_path.unlink()
                return src_path, mime
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, thumb_path)
            _prune_thumb_dir_if_needed(cache_root)
            return thumb_path, "image/jpeg"
        except OSError:
            try:
                tmp_path.unlink()
            except OSError:
                pass
            return src_path, mime
_INLINE_SAFE_VIDEO_MIMES = frozenset({"video/mp4", "video/quicktime", "video/webm", "video/x-m4v", "video/ogg"})
_IMAGE_FTYP_BRANDS = frozenset({b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"avif", b"avis"})
_VIDEO_FTYP_BRANDS = frozenset({
    b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1", b"hvc1", b"mp71",
    b"M4V ", b"M4VH", b"M4VP", b"qt  ", b"3gp4", b"3gp5", b"3gp6", b"3g2a", b"dash", b"MSNV", b"f4v ",
})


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


def detect_video_magic(raw: bytes, filename: str = "") -> tuple[str, str] | None:
    """Return (mime, extension) for MP4/MOV/M4V/WEBM/MKV/AVI/OGV magic bytes, else None."""
    if len(raw) < 12:
        return None
    ext = Path(str(filename or "")).suffix.lower()
    if raw[4:8] == b"ftyp":
        brand = raw[8:12]
        if brand in _IMAGE_FTYP_BRANDS:
            return None
        if brand == b"qt  " or (ext == ".mov" and brand in _VIDEO_FTYP_BRANDS):
            return ("video/quicktime", ".mov")
        if brand in (b"M4V ", b"M4VH", b"M4VP") or (ext == ".m4v" and brand in _VIDEO_FTYP_BRANDS):
            return ("video/mp4", ".m4v")
        if brand in _VIDEO_FTYP_BRANDS or (ext == ".mp4" and all(32 <= b < 127 for b in brand)):
            return ("video/mp4", ".mp4")
        return None
    if raw[:4] == b"\x1a\x45\xdf\xa3":
        if ext == ".mkv" or b"matroska" in raw[:64].lower():
            return ("video/x-matroska", ".mkv")
        return ("video/webm", ".webm")
    if raw[:4] == b"RIFF" and raw[8:12] == b"AVI ":
        return ("video/x-msvideo", ".avi")
    if raw[:4] == b"OggS" and ext == ".ogv":
        return ("video/ogg", ".ogv")
    return None


def _infer_kind(item: dict) -> str:
    explicit = str(item.get("kind") or "").strip().lower()
    if explicit in ("image", "video", "file"):
        return explicit
    mime = str(item.get("mime") or "").lower()
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("video/"):
        return "video"
    return "file"


def _strip_public(item):
    out = {k: item[k] for k in ("id", "filename", "mime", "size", "url") if k in item}
    out["kind"] = _infer_kind(item)
    if item.get("poster_url"):
        out["poster_url"] = item["poster_url"]
    for num_k in ("duration", "width", "height"):
        val = item.get(num_k)
        if isinstance(val, (int, float)) and val > 0:
            out[num_k] = val
    return out


def _probe_video_meta(video_path: Path) -> dict:
    """Inspect video duration and pixel dimensions via ffprobe if available."""
    meta: dict = {}
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin or not video_path.is_file():
        return meta
    try:
        proc = subprocess.run(
            [
                ffprobe_bin, "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height",
                "-show_entries", "format=duration",
                "-of", "json", str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=4.0,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            parsed = json.loads(proc.stdout)
            streams = parsed.get("streams") if isinstance(parsed, dict) else None
            if isinstance(streams, list) and streams and isinstance(streams[0], dict):
                w = int(streams[0].get("width") or 0)
                h = int(streams[0].get("height") or 0)
                if w > 0 and h > 0:
                    meta["width"] = w
                    meta["height"] = h
            fmt = parsed.get("format") if isinstance(parsed, dict) else None
            if isinstance(fmt, dict) and fmt.get("duration") is not None:
                dur = float(fmt["duration"])
                if dur > 0:
                    meta["duration"] = round(dur, 2)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        pass
    return meta


def _probe_and_extract_video_poster(video_path: Path, poster_path: Path) -> dict:
    """Best-effort ffprobe metadata + ffmpeg JPEG poster extraction for uploaded videos."""
    meta = _probe_video_meta(video_path)
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin or not video_path.is_file():
        return meta
    dur = float(meta.get("duration") or 0.0)
    seek = min(0.5, dur * 0.15) if dur > 0.2 else 0.0
    for attempt_seek in ([seek, 0.0] if seek > 0 else [0.0]):
        try:
            proc = subprocess.run(
                [
                    ffmpeg_bin, "-y", "-v", "error",
                    "-ss", f"{attempt_seek:.2f}",
                    "-i", str(video_path),
                    "-frames:v", "1",
                    "-vf", "scale='min(640,iw)':-2",
                    "-q:v", "4",
                    str(poster_path),
                ],
                capture_output=True,
                timeout=6.0,
                check=False,
            )
            if proc.returncode == 0 and poster_path.is_file() and poster_path.stat().st_size > 0:
                os.chmod(poster_path, 0o600)
                meta["poster_ok"] = True
                break
        except (OSError, subprocess.SubprocessError):
            break
    return meta


def ensure_video_keyframes(
    video_path: Path,
    aid: str,
    *,
    out_dir: Path | None = None,
    duration: float = 0.0,
    max_frames: int = 6,
) -> list[str]:
    """Extract representative JPEG keyframes for agent multimodal inspection (cached per upload ID)."""
    clean_id = re.sub(r"[^0-9A-Za-z._-]", "_", str(aid or "vid"))[:48] or "vid"
    frame_dir = out_dir if out_dir is not None else (video_path.parent / ".frames" / clean_id)
    if frame_dir.is_dir():
        cached = sorted(str(p) for p in frame_dir.glob("frame_*.jpg") if p.is_file() and p.stat().st_size > 0)
        if cached:
            return cached[:max_frames]
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin or not video_path.is_file():
        return []
    dur = float(duration or 0.0)
    if dur <= 0:
        dur = float(_probe_video_meta(video_path).get("duration") or 0.0)
    if dur >= 4.0:
        n = max(2, min(max_frames, int(round(dur / 2.5))))
    elif dur >= 1.5:
        n = min(max_frames, 3)
    else:
        n = 1
    frame_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    deadline = time.monotonic() + 12.0
    out_paths: list[str] = []
    for idx in range(n):
        rem = deadline - time.monotonic()
        if rem <= 0.4:
            break
        ts = (dur * (idx + 0.5) / n) if dur > 0.2 else 0.0
        dest = frame_dir / f"frame_{idx + 1:02d}.jpg"
        try:
            proc = subprocess.run(
                [
                    ffmpeg_bin, "-y", "-v", "error",
                    "-ss", f"{ts:.2f}",
                    "-i", str(video_path),
                    "-frames:v", "1",
                    "-vf", "scale='min(1280,iw)':-2",
                    "-q:v", "4",
                    str(dest),
                ],
                capture_output=True,
                timeout=min(4.0, rem),
                check=False,
            )
            if proc.returncode == 0 and dest.is_file() and dest.stat().st_size > 0:
                os.chmod(dest, 0o600)
                out_paths.append(str(dest))
        except (OSError, subprocess.SubprocessError):
            continue
    return out_paths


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


_CONVERTIBLE_IMAGE_EXTS = frozenset({".tif", ".tiff", ".bmp", ".heic", ".avif"})


def _is_convertible_image_bytes(raw: bytes, filename: str = "") -> bool:
    if len(raw) < 12:
        return False
    if raw[:4] in (b"II*\x00", b"MM\x00*"):
        return True
    if raw[:2] == b"BM":
        return True
    if raw[4:8] == b"ftyp" and raw[8:12] in _IMAGE_FTYP_BRANDS:
        return True
    return Path(str(filename or "")).suffix.lower() in _CONVERTIBLE_IMAGE_EXTS


def _maybe_convert_image_bytes_to_png(raw: bytes, filename: str = "") -> tuple[bytes, str] | None:
    """Convert macOS TIFF/BMP/HEIC/AVIF clipboard images to PNG via sips when available."""
    if not isinstance(raw, (bytes, bytearray)) or not raw or detect_image_magic(bytes(raw)):
        return None
    if not _is_convertible_image_bytes(bytes(raw), filename):
        return None
    if sys.platform != "darwin":
        return None
    sips_bin = shutil.which("sips")
    if not sips_bin:
        return None
    src_ext = Path(str(filename or "")).suffix.lower()
    if src_ext not in _CONVERTIBLE_IMAGE_EXTS:
        if raw[:4] in (b"II*\x00", b"MM\x00*"):
            src_ext = ".tiff"
        elif raw[:2] == b"BM":
            src_ext = ".bmp"
        else:
            src_ext = ".heic"
    try:
        with tempfile.TemporaryDirectory(prefix="veeco-img-") as td:
            src_path = Path(td) / f"in{src_ext}"
            dst_path = Path(td) / "out.png"
            src_path.write_bytes(bytes(raw))
            proc = subprocess.run(
                [sips_bin, "-s", "format", "png", str(src_path), "--out", str(dst_path)],
                capture_output=True,
                timeout=4.0,
                check=False,
            )
            if proc.returncode == 0 and dst_path.is_file():
                out = dst_path.read_bytes()
                if 0 < len(out) <= MAX_IMAGE_BYTES and detect_image_magic(out) == ("image/png", ".png"):
                    stem = Path(str(filename or "pasted-image")).stem.strip()[:72] or "pasted-image"
                    return (out, f"{stem}.png")
    except (OSError, subprocess.SubprocessError):
        return None
    return None


_KEYFRAME_PREWARM_SEM = threading.Semaphore(2)


def prewarm_video_keyframes_async(video_path: Path, aid: str, *, duration: float = 0.0) -> None:
    """Extract representative video keyframes in a bounded background thread after upload."""
    if not video_path or not aid:
        return

    def _run() -> None:
        if not _KEYFRAME_PREWARM_SEM.acquire(blocking=False):
            return
        try:
            ensure_video_keyframes(video_path, aid, duration=duration)
        except Exception:
            pass
        finally:
            _KEYFRAME_PREWARM_SEM.release()

    threading.Thread(target=_run, name=f"veeco-kf-{str(aid)[:8]}", daemon=True).start()


def _public_upload_dict(meta: dict) -> dict:
    out = {
        "id": meta["id"],
        "line": meta["line"],
        "filename": meta["filename"],
        "mime": meta["mime"],
        "kind": meta["kind"],
        "size": meta["size"],
        "url": f"/api/office/upload/{meta['id']}",
    }
    if meta.get("poster_url"):
        out["poster_url"] = meta["poster_url"]
    for num_k in ("duration", "width", "height"):
        if num_k in meta:
            out[num_k] = meta[num_k]
    return out


def stage_upload_stream(
    root: Path,
    line: str,
    stream,
    content_len: int,
    filename: str = "",
    *,
    allow_file: bool = False,
    allow_video: bool = False,
    chunk_size: int = 256 * 1024,
) -> tuple[dict, Path]:
    """Stream an HTTP upload body directly to disk and extract video metadata outside SQLite tx."""
    clean_line = str(line or "").strip()
    if not clean_line or len(clean_line) > 64:
        raise Problem("请选择所属组织线")
    max_bytes = MAX_VIDEO_BYTES if (allow_video or allow_file) else MAX_IMAGE_BYTES
    if not isinstance(content_len, int) or not (1 <= content_len <= max_bytes):
        limit_mb = max_bytes // (1024 * 1024)
        label = "视频" if allow_video else ("文件" if allow_file else "图片")
        raise Problem(f"{label}大小须在 1B 到 {limit_mb}MB 之间")

    up_dir = Path(root) / "uploads"
    up_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".up-", dir=str(up_dir))
    head = bytearray()
    total_read = 0
    dest: Path | None = None
    poster_dest: Path | None = None
    try:
        with os.fdopen(fd, "wb") as fp:
            remaining = content_len
            while remaining > 0:
                piece = stream.read(min(chunk_size, remaining))
                if not piece:
                    break
                if len(head) < 128:
                    head.extend(piece[: 128 - len(head)])
                fp.write(piece)
                total_read += len(piece)
                remaining -= len(piece)
        if total_read <= 0 or total_read > max_bytes:
            limit_mb = max_bytes // (1024 * 1024)
            label = "视频" if allow_video else ("文件" if allow_file else "图片")
            raise Problem(f"{label}大小须在 1B 到 {limit_mb}MB 之间")

        head_bytes = bytes(head)
        img_kind = detect_image_magic(head_bytes)
        if not img_kind and total_read <= MAX_IMAGE_BYTES and _is_convertible_image_bytes(head_bytes, filename):
            raw_img = Path(tmp_name).read_bytes()
            converted = _maybe_convert_image_bytes_to_png(raw_img, filename)
            if converted:
                conv_bytes, filename = converted
                Path(tmp_name).write_bytes(conv_bytes)
                total_read = len(conv_bytes)
                head_bytes = conv_bytes[:128]
                img_kind = detect_image_magic(head_bytes)

        vid_kind = None if img_kind else detect_video_magic(head_bytes, filename)
        att_kind = "image"
        if img_kind:
            if total_read > MAX_IMAGE_BYTES:
                raise Problem(f"图片大小须在 1B 到 {MAX_IMAGE_BYTES // (1024 * 1024)}MB 之间")
            mime, ext = img_kind
        elif vid_kind and (allow_video or allow_file):
            if total_read > MAX_VIDEO_BYTES:
                raise Problem(f"视频大小须在 1B 到 {MAX_VIDEO_BYTES // (1024 * 1024)}MB 之间")
            mime, ext = vid_kind
            att_kind = "video"
        elif allow_file:
            if total_read > MAX_FILE_BYTES:
                raise Problem(f"文件大小须在 1B 到 {MAX_FILE_BYTES // (1024 * 1024)}MB 之间")
            file_type = _safe_file_type(filename)
            if not file_type:
                raise Problem("仅支持 PNG / JPG / WEBP / GIF 图片、常见视频及文档/代码附件")
            mime, ext = file_type
            att_kind = "file"
        elif allow_video:
            raise Problem("仅支持 MP4 / MOV / WEBM / M4V / MKV 视频格式")
        else:
            raise Problem("仅支持 PNG / JPG / WEBP / GIF 图片")

        name_raw = Path(str(filename or "")).name.strip()[:80]
        default_name = f"video{ext}" if att_kind == "video" else (f"image{ext}" if att_kind == "image" else f"file{ext}")
        safe_name = name_raw or default_name

        aid = uid()
        rel = f"uploads/{aid}{ext}"
        dest = up_dir / f"{aid}{ext}"
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, dest)
        tmp_name = ""

        meta = {
            "id": aid,
            "line": clean_line,
            "filename": safe_name,
            "mime": mime,
            "kind": att_kind,
            "size": total_read,
            "ext": ext,
            "rel": rel,
            "created": now(),
        }
        if att_kind == "video":
            poster_rel = f"uploads/{aid}.poster.jpg"
            poster_dest = up_dir / f"{aid}.poster.jpg"
            vmeta = _probe_and_extract_video_poster(dest, poster_dest)
            for num_k in ("duration", "width", "height"):
                if num_k in vmeta:
                    meta[num_k] = vmeta[num_k]
            if vmeta.get("poster_ok"):
                meta["poster_rel"] = poster_rel
                meta["poster_url"] = f"/api/office/upload/{aid}?poster=1"
        return meta, dest
    except Exception:
        for p in (tmp_name, dest, poster_dest):
            if p:
                try:
                    os.unlink(p)
                except OSError:
                    pass
        raise


def commit_staged_upload(db, staged_meta: dict) -> dict:
    """Persist staged upload metadata in a brief SQLite transaction."""
    clean_line = str(staged_meta.get("line") or "").strip()
    one(db, "SELECT id FROM lines WHERE id=?", (clean_line,))
    aid = str(staged_meta["id"])
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (f"upload:{aid}", pack(staged_meta)))
    return _public_upload_dict(staged_meta)


def save_upload_bytes(
    db,
    root: Path,
    line: str,
    raw: bytes,
    filename: str = "",
    *,
    allow_file: bool = False,
    allow_video: bool = False,
) -> dict:
    """Validate raw image/video/file bytes, write safely under line-scoped uploads/, and record metadata."""
    clean_line = str(line or "").strip()
    if not clean_line or len(clean_line) > 64:
        raise Problem("请选择所属组织线")
    one(db, "SELECT id FROM lines WHERE id=?", (clean_line,))
    max_bytes = MAX_VIDEO_BYTES if (allow_video or allow_file) else MAX_IMAGE_BYTES
    if not isinstance(raw, (bytes, bytearray)) or not (1 <= len(raw) <= max_bytes):
        limit_mb = max_bytes // (1024 * 1024)
        label = "视频" if allow_video else ("文件" if allow_file else "图片")
        raise Problem(f"{label}大小须在 1B 到 {limit_mb}MB 之间")
    raw_bytes = bytes(raw)
    img_kind = detect_image_magic(raw_bytes)
    if not img_kind:
        converted = _maybe_convert_image_bytes_to_png(raw_bytes, filename)
        if converted:
            raw_bytes, filename = converted
            img_kind = detect_image_magic(raw_bytes)
    vid_kind = None if img_kind else detect_video_magic(raw_bytes, filename)
    att_kind = "image"
    if img_kind:
        if len(raw_bytes) > MAX_IMAGE_BYTES:
            raise Problem(f"图片大小须在 1B 到 {MAX_IMAGE_BYTES // (1024 * 1024)}MB 之间")
        mime, ext = img_kind
    elif vid_kind and (allow_video or allow_file):
        if len(raw_bytes) > MAX_VIDEO_BYTES:
            raise Problem(f"视频大小须在 1B 到 {MAX_VIDEO_BYTES // (1024 * 1024)}MB 之间")
        mime, ext = vid_kind
        att_kind = "video"
    elif allow_file:
        if len(raw_bytes) > MAX_FILE_BYTES:
            raise Problem(f"文件大小须在 1B 到 {MAX_FILE_BYTES // (1024 * 1024)}MB 之间")
        file_type = _safe_file_type(filename)
        if not file_type:
            raise Problem("仅支持 PNG / JPG / WEBP / GIF 图片、常见视频及文档/代码附件")
        mime, ext = file_type
        att_kind = "file"
    elif allow_video:
        raise Problem("仅支持 MP4 / MOV / WEBM / M4V / MKV 视频格式")
    else:
        raise Problem("仅支持 PNG / JPG / WEBP / GIF 图片")
    name_raw = Path(str(filename or "")).name.strip()[:80]
    default_name = f"video{ext}" if att_kind == "video" else (f"image{ext}" if att_kind == "image" else f"file{ext}")
    safe_name = name_raw or default_name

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
    if att_kind == "video":
        poster_rel = f"uploads/{aid}.poster.jpg"
        poster_dest = up_dir / f"{aid}.poster.jpg"
        vmeta = _probe_and_extract_video_poster(dest, poster_dest)
        for num_k in ("duration", "width", "height"):
            if num_k in vmeta:
                meta[num_k] = vmeta[num_k]
        if vmeta.get("poster_ok"):
            meta["poster_rel"] = poster_rel
            meta["poster_url"] = f"/api/office/upload/{aid}?poster=1"

    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (f"upload:{aid}", pack(meta)))
    out = {
        "id": aid,
        "line": clean_line,
        "filename": safe_name,
        "mime": mime,
        "kind": att_kind,
        "size": len(raw_bytes),
        "url": f"/api/office/upload/{aid}",
    }
    if meta.get("poster_url"):
        out["poster_url"] = meta["poster_url"]
    for num_k in ("duration", "width", "height"):
        if num_k in meta:
            out[num_k] = meta[num_k]
    return out


def save_upload(db, root: Path, data: dict) -> dict:
    """Validate base64 image, video, or file payload, write safely under uploads/, and record metadata."""
    line = field(data, "line", 64)
    raw_kind = str(data.get("kind") or "").strip().lower()
    fname = str(data.get("filename") or "")
    allow_file = raw_kind == "file"
    allow_video = raw_kind == "video" or (allow_file and Path(fname).suffix.lower() in ALLOWED_VIDEO_EXTS)
    raw_b64 = str(data.get("data_base64") or "").strip()
    if raw_b64.lower().startswith("data:") and "," in raw_b64:
        raw_b64 = raw_b64.split(",", 1)[1].strip()
    b64_limit = 28_000_000 if allow_video else 35_000_000
    if not raw_b64 or len(raw_b64) > b64_limit:
        if allow_video:
            raise Problem("请提供有效的视频内容（Base64 上限 20MB，更大视频请走二进制上传）")
        raise Problem("请提供有效的文件内容（最大 25MB）" if allow_file else "请提供有效的图片内容（最大 25MB）")
    try:
        raw = base64.b64decode(raw_b64, validate=True)
    except (ValueError, binascii.Error):
        raise Problem("附件数据编码无效")
    return save_upload_bytes(db, root, line, raw, fname, allow_file=allow_file, allow_video=allow_video)


def is_inline_safe_upload(meta: dict) -> bool:
    kind = _infer_kind(meta)
    mime = str(meta.get("mime") or "").lower()
    if kind == "image":
        return mime in _INLINE_SAFE_IMAGE_MIMES
    if kind == "video":
        return mime in _INLINE_SAFE_VIDEO_MIMES
    return False


def load_upload_path(db, root: Path, aid: str, *, poster: bool = False) -> tuple[Path, str, dict]:
    """Validate upload ID and containment and return (disk_path, mime, metadata)."""
    if not ALLOWED_ID_RE.match(aid or ""):
        raise Problem("附件不存在", 404)
    row = db.execute("SELECT value FROM meta WHERE key=?", (f"upload:{aid}",)).fetchone()
    if not row:
        raise Problem("附件不存在", 404)
    meta = json.loads(row["value"] if isinstance(row, sqlite3.Row) else row[0])
    up_root = (Path(root) / "uploads").resolve()
    if poster:
        rel_val = meta.get("poster_rel")
        if not isinstance(rel_val, str) or not rel_val:
            raise Problem("视频封面不存在", 404)
        full = (Path(root) / rel_val).resolve()
        if not full.is_relative_to(up_root) or not full.is_file():
            raise Problem("视频封面不存在", 404)
        stem = Path(str(meta.get("filename") or "video")).stem or "video"
        poster_meta = {**meta, "kind": "image", "mime": "image/jpeg", "filename": f"{stem}.poster.jpg"}
        return full, "image/jpeg", poster_meta
    full = (Path(root) / meta["rel"]).resolve()
    if not full.is_relative_to(up_root) or not full.is_file():
        raise Problem("附件不存在", 404)
    return full, meta["mime"], meta


def load_upload(db, root: Path, aid: str):
    """Load an uploaded attachment binary after verifying ID format, metadata, and root containment."""
    full, mime, meta = load_upload_path(db, root, aid)
    return full.read_bytes(), mime, meta


MAX_TASK_ATTACHMENTS = 24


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
        raise Problem(f"单次最多附带 {MAX_ATTACHMENTS} 个文件/图片")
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
            "source_line": meta.get("line"),
            "filename": meta["filename"],
            "mime": meta["mime"],
            "kind": _infer_kind(meta),
            "size": meta["size"],
            "url": f"/api/office/upload/{aid}",
            "rel": meta["rel"],
            **({"poster_url": meta["poster_url"]} if meta.get("poster_url") else {}),
            **({"poster_rel": meta["poster_rel"]} if meta.get("poster_rel") else {}),
            **({"duration": meta["duration"]} if meta.get("duration") else {}),
            **({"width": meta["width"]} if meta.get("width") else {}),
            **({"height": meta["height"]} if meta.get("height") else {}),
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
        resolved_items.append({**pub, "source_line": it.get("source_line")})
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


def draft_attachment_ids(db, thread, message, line, ids):
    """Give explicitly supplied personal uploads a project reference without moving the original.

    `message` may be a single user message ID or a sequence of verified user message IDs
    from the same thread (e.g., coalesced multi-part bursts or multi-turn unconsumed shelf items).
    """
    if not ids:
        return []
    if isinstance(message, (list, tuple, set)):
        msg_ids = [str(m).strip() for m in message if str(m or "").strip()]
    else:
        msg_ids = [str(message).strip()] if str(message or "").strip() else []
    if not msg_ids:
        raise Problem("附件不属于这条消息", 403)
    msg_ids = list(dict.fromkeys(msg_ids))
    ph = ",".join("?" for _ in msg_ids)
    owned = db.execute(
        f"SELECT COUNT(*) FROM agent_messages WHERE thread=? AND role='user' AND id IN ({ph})",
        (thread, *msg_ids),
    ).fetchone()[0]
    att_map = message_attachments_map(db, "agent_msg_attachments", msg_ids)
    submitted_ids = {a["id"] for mid in msg_ids for a in att_map.get(mid, []) if a.get("id")}
    if owned != len(msg_ids) or not set(ids).issubset(submitted_ids):
        raise Problem("附件不属于这条消息", 403)
    scoped = []
    for aid in ids:
        row = db.execute("SELECT value FROM meta WHERE key=?", ("upload:" + aid,)).fetchone()
        if not row:
            raise Problem("附件已不可用，请重新上传")
        meta = json.loads(row[0])
        if meta["line"] == line:
            scoped.append(aid)
        elif meta["line"] == "personal":
            # Upload bytes are immutable. Only the new ID belongs to the selected line.
            ref = uid()
            meta.update(id=ref, line=line)
            if meta.get("poster_url"):
                meta["poster_url"] = f"/api/office/upload/{ref}?poster=1"
            db.execute("INSERT INTO meta(key,value) VALUES(?,?)", ("upload:" + ref, pack(meta)))
            scoped.append(ref)
        else:
            raise Problem("请在附件所属项目起草，或在目标项目重新上传附件", 403)
    return scoped


def bind_attachments(db, cid: str, line: str, attachment_ids) -> list[dict]:
    """Bind up to MAX_ATTACHMENTS line-scoped uploads to candidate/task ID."""
    items = _resolve_upload_items(db, line, attachment_ids)
    if not items:
        return []
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (f"cand_attachments:{cid}", pack(items)))
    return [_strip_public(it) for it in items]


def append_attachments(db, cid: str, line: str, attachment_ids) -> list[dict]:
    """Append up to MAX_ATTACHMENTS uploads onto an existing task across turns (keeps latest MAX_TASK_ATTACHMENTS)."""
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
    from .store import meta_prefix_rows

    out = {}
    for row in meta_prefix_rows(db, "cand_attachments:"):
        cid = row["key"].split(":", 1)[1]
        try:
            items = json.loads(row["value"] or "[]")
        except ValueError:
            items = []
        if isinstance(items, list) and items:
            out[cid] = [_strip_public(it) for it in items if isinstance(it, dict)]
    return out


def task_attachments(db, cid: str) -> list[dict]:
    """Return public attachment dicts for a single task or candidate ID."""
    clean_id = str(cid or "").strip()
    if not clean_id:
        return []
    row = db.execute("SELECT value FROM meta WHERE key=?", (f"cand_attachments:{clean_id}",)).fetchone()
    if not row or not row["value"]:
        return []
    try:
        items = json.loads(row["value"] or "[]")
    except ValueError:
        return []
    if not isinstance(items, list):
        return []
    return [_strip_public(it) for it in items if isinstance(it, dict)]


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
            entry = {**_strip_public(it), "path": str(full)}
            poster_rel = it.get("poster_rel")
            if isinstance(poster_rel, str) and poster_rel:
                p_full = (base / poster_rel).resolve()
                if p_full.is_relative_to(up_root) and p_full.is_file():
                    entry["poster_path"] = str(p_full)
            resolved.append(entry)
    return resolved[-MAX_ATTACHMENTS:]


MAX_INSPECT_PATHS = 16
_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
_POSIX_SHELL_UNESCAPE_RE = re.compile(r"\\([ \t'\"()&\[\];!$`~])")


def normalize_local_path(raw: str) -> str | None:
    """Normalize a candidate local filesystem path (supports ~, file://, shell quotes/escapes)."""
    text = str(raw or "").strip()
    if not text or len(text) > 4096 or "\x00" in text or "\n" in text or "\r" in text:
        return None
    if text.lower().startswith("file://"):
        parsed = urlparse(text)
        if parsed.scheme.lower() != "file":
            return None
        if parsed.netloc and parsed.netloc.lower() != "localhost":
            return None
        text = unquote(parsed.path or "")
        if not text:
            return None
    elif len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        text = text[1:-1]
    elif "\\" in text and not _WIN_DRIVE_RE.match(text):
        text = _POSIX_SHELL_UNESCAPE_RE.sub(r"\1", text)
    if text.startswith("~"):
        text = os.path.expanduser(text)
    if not (text.startswith("/") or _WIN_DRIVE_RE.match(text)):
        return None
    return text


def inspect_local_paths(raw_paths) -> list[dict]:
    """Inspect up to MAX_INSPECT_PATHS candidate local paths and return directory/file metadata."""
    if not isinstance(raw_paths, list):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for raw in raw_paths[:MAX_INSPECT_PATHS]:
        norm = normalize_local_path(str(raw or ""))
        if not norm:
            continue
        try:
            p = Path(norm)
            exists = p.exists()
            resolved_str = str(p.resolve()) if exists else str(p)
        except OSError:
            continue
        if resolved_str in seen:
            continue
        seen.add(resolved_str)
        is_dir = False
        is_file = False
        size = 0
        if exists:
            try:
                is_dir = p.is_dir()
                if not is_dir:
                    is_file = p.is_file()
                    if is_file:
                        size = int(p.stat().st_size)
            except OSError:
                exists = False
        name = p.name or resolved_str
        out.append({
            "raw": str(raw or ""),
            "path": resolved_str,
            "name": name,
            "exists": exists,
            "is_dir": is_dir,
            "is_file": is_file,
            "size": size,
        })
    return out


_MAC_CLIPBOARD_PATHS_JXA = """
ObjC.import("AppKit");
var pb = $.NSPasteboard.generalPasteboard;
var out = [];
var arr = pb.propertyListForType("NSFilenamesPboardType");
if (arr && !arr.isNil() && arr.count) {
  for (var i = 0; i < arr.count; i++) {
    var s = ObjC.unwrap(arr.objectAtIndex(i));
    if (s) out.push(String(s));
  }
}
if (!out.length) {
  var objs = pb.readObjectsForClassesOptions($([$.NSURL]), $({NSPasteboardURLReadingFileURLsOnlyKey: true}));
  if (objs && !objs.isNil() && objs.count) {
    for (var i = 0; i < objs.count; i++) {
      var u = objs.objectAtIndex(i);
      if (u && !u.isNil()) {
        var fp = u.filePathURL;
        var p = fp && !fp.isNil() ? ObjC.unwrap(fp.path) : ObjC.unwrap(u.path);
        if (p) out.push(String(p));
      }
    }
  }
}
JSON.stringify(out);
""".strip()


def read_local_clipboard_paths() -> list[dict]:
    """Read copied file/folder paths from the local OS clipboard and inspect them."""
    raw_paths: list[str] = []
    if sys.platform == "darwin":
        try:
            proc = subprocess.run(
                ["osascript", "-l", "JavaScript", "-e", _MAC_CLIPBOARD_PATHS_JXA],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                parsed = json.loads(proc.stdout.strip())
                if isinstance(parsed, list):
                    raw_paths = [str(x) for x in parsed if isinstance(x, str) and x.strip()]
        except (OSError, ValueError, subprocess.SubprocessError):
            raw_paths = []
    elif sys.platform.startswith("linux"):
        cmds = []
        if shutil.which("wl-paste"):
            cmds.append(["wl-paste", "--no-newline", "--type", "text/uri-list"])
        if shutil.which("xclip"):
            cmds.append(["xclip", "-o", "-selection", "clipboard", "-t", "text/uri-list"])
        for cmd in cmds:
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1.5, check=False)
                if proc.returncode == 0 and proc.stdout.strip():
                    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip() and not ln.strip().startswith("#")]
                    raw_paths = [ln for ln in lines if ln.lower().startswith("file://")]
                    if raw_paths:
                        break
            except (OSError, subprocess.SubprocessError):
                continue
    if not raw_paths:
        return []
    return [it for it in inspect_local_paths(raw_paths) if it.get("exists")]


_MAC_CLIPBOARD_IMAGE_JXA = """
ObjC.import("AppKit");
ObjC.import("Foundation");
function run(argv) {
  var outPath = argv && argv.length ? String(argv[0]) : "";
  if (!outPath) return JSON.stringify({ok: false});
  var pb = $.NSPasteboard.generalPasteboard;
  var data = pb.dataForType("public.png");
  if (data && !data.isNil() && Number(data.length) > 0) {
    data.writeToFileAtomically(outPath, true);
    return JSON.stringify({ok: true, ext: ".png"});
  }
  data = pb.dataForType("public.jpeg");
  if (data && !data.isNil() && Number(data.length) > 0) {
    data.writeToFileAtomically(outPath, true);
    return JSON.stringify({ok: true, ext: ".jpg"});
  }
  var img = $.NSImage.alloc.initWithPasteboard(pb);
  if (img && !img.isNil()) {
    var tiff = img.TIFFRepresentation;
    if (tiff && !tiff.isNil()) {
      var rep = $.NSBitmapImageRep.imageRepWithData(tiff);
      if (rep && !rep.isNil()) {
        var png = rep.representationUsingTypeProperties(4, $.NSDictionary.dictionary);
        if (png && !png.isNil() && Number(png.length) > 0) {
          png.writeToFileAtomically(outPath, true);
          return JSON.stringify({ok: true, ext: ".png"});
        }
      }
    }
  }
  return JSON.stringify({ok: false});
}
""".strip()

_LOCAL_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".avif", ".heic", ".jfif"})


def read_local_clipboard_image() -> tuple[bytes, str] | None:
    """Read raw image bytes from the local OS clipboard (handles PNG/JPEG/TIFF/WeChat/Feishu native images)."""
    if sys.platform == "darwin":
        try:
            with tempfile.TemporaryDirectory(prefix="veeco-clip-") as td:
                out_path = Path(td) / "clip.bin"
                proc = subprocess.run(
                    ["osascript", "-l", "JavaScript", "-e", _MAC_CLIPBOARD_IMAGE_JXA, str(out_path)],
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip() and out_path.is_file():
                    parsed = json.loads(proc.stdout.strip())
                    if isinstance(parsed, dict) and parsed.get("ok"):
                        raw = out_path.read_bytes()
                        if 1 <= len(raw) <= MAX_IMAGE_BYTES:
                            ext = str(parsed.get("ext") or ".png")
                            if ext not in (".png", ".jpg"):
                                ext = ".png"
                            return (raw, f"pasted-image{ext}")
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        return None
    if sys.platform.startswith("linux"):
        cmds = []
        if shutil.which("wl-paste"):
            cmds.append(["wl-paste", "--type", "image/png"])
        if shutil.which("xclip"):
            cmds.append(["xclip", "-o", "-selection", "clipboard", "-t", "image/png"])
        for cmd in cmds:
            try:
                proc = subprocess.run(cmd, capture_output=True, timeout=2.0, check=False)
                if proc.returncode == 0 and proc.stdout and 1 <= len(proc.stdout) <= MAX_IMAGE_BYTES:
                    if detect_image_magic(proc.stdout):
                        return (proc.stdout, "pasted-image.png")
            except (OSError, subprocess.SubprocessError):
                continue
    return None


def read_local_files_for_upload(raw_paths) -> list[dict]:
    """Read existing local image/video/supported files outside DB transactions for composer paste import."""
    inspected = inspect_local_paths(raw_paths if isinstance(raw_paths, list) else [])
    out: list[dict] = []
    for item in inspected:
        if len(out) >= MAX_ATTACHMENTS:
            break
        if not item.get("exists") or not item.get("is_file") or item.get("is_dir"):
            continue
        fpath = Path(str(item.get("path") or ""))
        size = int(item.get("size") or 0)
        if size <= 0:
            continue
        ext = fpath.suffix.lower()
        is_img_ext = ext in _LOCAL_IMAGE_EXTS
        is_vid_ext = ext in ALLOWED_VIDEO_EXTS
        is_doc_ext = ext in ALLOWED_FILE_EXTS
        max_lim = MAX_VIDEO_BYTES if is_vid_ext else MAX_IMAGE_BYTES
        if size > max_lim:
            continue
        try:
            if not (is_img_ext or is_vid_ext or is_doc_ext):
                with fpath.open("rb") as fp:
                    head = fp.read(64)
                if not (detect_image_magic(head) or _is_convertible_image_bytes(head, fpath.name)):
                    continue
                is_img_ext = True
            raw = fpath.read_bytes()
        except OSError:
            continue
        if not raw:
            continue
        fname = fpath.name or "pasted-file"
        if is_img_ext and not detect_image_magic(raw):
            converted = _maybe_convert_image_bytes_to_png(raw, fname)
            if converted:
                raw, fname = converted
        out.append({
            "raw": raw,
            "filename": fname,
            "allow_file": bool(is_doc_ext and not is_img_ext and not is_vid_ext),
            "allow_video": bool(is_vid_ext),
        })
    return out
