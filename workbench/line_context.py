"""Project context container per org line (managed workspace, optional local root dir, git branch, docs, instructions)."""
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import urllib.parse

from .store import AGENTS, FLOWS, Problem, now, one, rows

SCHEMA = """
CREATE TABLE IF NOT EXISTS line_contexts (
 line TEXT PRIMARY KEY REFERENCES lines ON DELETE CASCADE,
 root_path TEXT NOT NULL DEFAULT '',
 git_mode TEXT NOT NULL DEFAULT 'direct',
 instructions TEXT NOT NULL DEFAULT '',
 auto_docs INTEGER NOT NULL DEFAULT 1,
 default_flow TEXT NOT NULL DEFAULT '',
 default_agent TEXT NOT NULL DEFAULT '',
 updated INTEGER NOT NULL DEFAULT 0
);
"""

GIT_MODES = ("serial", "readonly", "direct")
DOC_FILENAMES = ("AGENTS.md", "CLAUDE.md", ".cursorrules", "README.md")
MAX_DOC_READ_BYTES = 16 * 1024
MAX_DOC_EXCERPT_CHARS = 3000
MAX_TOTAL_EXCERPT_CHARS = 6000
MAX_INSTRUCTIONS_CHARS = 4000
_SAFE_LINE_ID_RE = re.compile(r"[^A-Za-z0-9._-]+")
_MENTIONED_PATH_RE = re.compile(
    r"(?:^|[\s\"'`(（【])((?:~/|/Users/|/home/|/Volumes/|/opt/|/srv/|/workspace/|/tmp/|/private/tmp/|/private/var/folders/|/var/folders/)[^\s\"'`<>()\[\]{}，。；：！？]+)"
)
_EXCLUDED_HOME_SUBS = frozenset({
    "Desktop", "Documents", "Downloads", "Library", "Movies", "Music", "Pictures", "Public",
})

_FORBIDDEN_EXACT_DIRS = frozenset({
    "/",
    "/System",
    "/usr",
    "/etc",
    "/bin",
    "/sbin",
    "/var",
    "/private",
    "/private/etc",
    "/private/var",
    "/Library",
    "/Applications",
    "/dev",
    "/proc",
    "/sys",
    "/root",
    "/Users",
    "/home",
})
_FORBIDDEN_SUBTREES = (
    "/System",
    "/usr",
    "/etc",
    "/bin",
    "/sbin",
    "/Library",
    "/private/etc",
    "/dev",
    "/proc",
    "/sys",
)


def _is_under(path: Path, parent: Path) -> bool:
    return path == parent or path.is_relative_to(parent)


def validate_root_path(raw: str) -> str:
    """Validate and canonicalize a local project root directory."""
    text = str(raw or "").strip()
    if not text:
        return ""
    if len(text) > 1000 or "\x00" in text:
        raise Problem("项目目录路径格式无效")
    try:
        resolved = Path(text).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise Problem(f"无法解析项目目录路径：{exc}") from None
    if not resolved.exists() or not resolved.is_dir():
        raise Problem("项目目录不存在或不是文件夹")

    resolved_str = str(resolved)
    if resolved_str in _FORBIDDEN_EXACT_DIRS:
        raise Problem("不允许将系统根目录或用户根容器设为项目目录")

    # Allow /tmp, /private/tmp, /private/var/folders (macOS temp dirs) while blocking system trees.
    allowed_var_folders = Path("/private/var/folders")
    allowed_tmp = Path("/private/tmp")
    is_allowed_temp = _is_under(resolved, allowed_tmp) or _is_under(resolved, allowed_var_folders)
    if not is_allowed_temp:
        for tree in _FORBIDDEN_SUBTREES:
            if _is_under(resolved, Path(tree)):
                raise Problem("不允许绑定系统受保护目录作为项目目录")
        if _is_under(resolved, Path("/private/var")) or _is_under(resolved, Path("/var")):
            raise Problem("不允许绑定系统 /var 目录作为项目目录")

    home = Path.home().resolve()
    for sens in (".ssh", ".gnupg", ".aws"):
        if _is_under(resolved, home / sens) or _is_under(resolved, Path("/root") / sens) or resolved.name == sens:
            raise Problem(f"不允许将敏感凭据目录（{sens}）设为项目目录")
    return resolved_str


def detect_git_branch(root: Path) -> str:
    """Read current git branch or short detached commit using pure file I/O."""
    try:
        git_entry = root / ".git"
        git_dir: Path | None = None
        if git_entry.is_dir():
            git_dir = git_entry
        elif git_entry.is_file():
            raw_ptr = git_entry.read_text(encoding="utf-8", errors="replace").strip()
            for line in raw_ptr.splitlines():
                if line.lower().startswith("gitdir:"):
                    target = line.split(":", 1)[1].strip()
                    cand = Path(target)
                    if not cand.is_absolute():
                        cand = (root / cand).resolve()
                    if cand.is_dir():
                        git_dir = cand
                    break
        if git_dir is None:
            return ""
        head_file = git_dir / "HEAD"
        if not head_file.is_file():
            return ""
        head = head_file.read_text(encoding="utf-8", errors="replace").strip()
        if not head:
            return ""
        if head.startswith("ref:"):
            ref = head.split(":", 1)[1].strip()
            if ref.startswith("refs/heads/"):
                return ref[len("refs/heads/"):].strip()
            return ref.rsplit("/", 1)[-1].strip()
        if len(head) >= 7 and all(ch in "0123456789abcdefABCDEF" for ch in head[:7]):
            return head[:7].lower()
    except OSError:
        return ""
    return ""


def discover_project_docs(root: Path, *, include_excerpts: bool = False) -> tuple[list[dict], list[dict]]:
    """Inspect whitelisted project rule/doc files without leaving root."""
    doc_files: list[dict] = []
    excerpts: list[dict] = []
    try:
        resolved_root = root.resolve()
    except OSError:
        return [], []
    if not resolved_root.is_dir():
        return [], []

    total_chars = 0
    for name in DOC_FILENAMES:
        cand = resolved_root / name
        try:
            real = cand.resolve()
            if not real.is_relative_to(resolved_root) or not real.is_file():
                continue
            stat = real.stat()
            with real.open("rb") as fp:
                raw = fp.read(MAX_DOC_READ_BYTES)
        except OSError:
            continue
        if b"\x00" in raw:
            continue
        digest_hex = hashlib.sha256(raw).hexdigest()[:12]
        doc_files.append({
            "name": name,
            "size": int(stat.st_size),
            "hash": digest_hex,
        })
        if include_excerpts and total_chars < MAX_TOTAL_EXCERPT_CHARS:
            text = raw.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            budget = min(MAX_DOC_EXCERPT_CHARS, MAX_TOTAL_EXCERPT_CHARS - total_chars)
            if len(text) > budget:
                snippet = text[:budget].rstrip() + "\n…（已按上下文预算截断）"
            else:
                snippet = text
            total_chars += min(len(text), budget)
            excerpts.append({
                "name": name,
                "hash": digest_hex,
                "content": snippet,
            })
    return doc_files, excerpts


def managed_project_dir(store_root: Path | str, line_id: str, *, create: bool = False) -> Path:
    """Return the Apliot-managed workspace directory for a project under store_root/projects/<line_id>."""
    projects_root = (Path(store_root) / "projects").resolve()
    safe_id = _SAFE_LINE_ID_RE.sub("-", str(line_id or "personal")).strip("-") or "personal"
    target = (projects_root / safe_id).resolve()
    if not target.is_relative_to(projects_root):
        raise Problem("项目工作区路径越界")
    if create:
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
    return target


def detect_mentioned_project_path(text: str) -> str:
    """Extract the first existing, non-system local directory explicitly referenced in user text."""
    raw = str(text or "")
    if not raw:
        return ""
    try:
        home_resolved = str(Path.home().resolve())
    except OSError:
        home_resolved = ""
    for m in _MENTIONED_PATH_RE.finditer(raw):
        cand = m.group(1).rstrip(".,;:!?`'\"）)】")
        if not cand:
            continue
        try:
            resolved = validate_root_path(cand)
        except Problem:
            continue
        if resolved and resolved != home_resolved:
            return resolved
    return ""


def empty_context(line_id: str, *, store_root: Path | str | None = None) -> dict:
    managed = str(managed_project_dir(store_root, line_id, create=False)) if store_root else ""
    return {
        "line": str(line_id or ""),
        "root_path": "",
        "root_name": "",
        "managed_root_path": managed,
        "is_managed_root": True,
        "path_exists": False,
        "git_branch": "",
        "git_mode": "direct",
        "instructions": "",
        "auto_docs": True,
        "default_flow": "",
        "default_agent": "",
        "doc_files": [],
        "updated": 0,
    }


def _hydrate_context(
    row: dict | None,
    line_id: str,
    *,
    include_excerpts: bool = False,
    store_root: Path | str | None = None,
) -> dict:
    if not row:
        out = empty_context(line_id, store_root=store_root)
        if include_excerpts:
            out["doc_excerpts"] = []
        return out
    root_path = str(row.get("root_path") or "").strip()
    git_mode = str(row.get("git_mode") or "direct").strip()
    if git_mode not in GIT_MODES:
        git_mode = "direct"
    auto_docs = bool(int(row.get("auto_docs", 1)))
    path_exists = False
    root_name = ""
    git_branch = ""
    doc_files: list[dict] = []
    excerpts: list[dict] = []
    if root_path:
        p = Path(root_path)
        root_name = p.name or root_path
        try:
            path_exists = p.is_dir()
        except OSError:
            path_exists = False
        if path_exists:
            git_branch = detect_git_branch(p)
            doc_files, excerpts = discover_project_docs(p, include_excerpts=(include_excerpts and auto_docs))
    managed = str(managed_project_dir(store_root, line_id, create=False)) if store_root else ""
    out = {
        "line": str(line_id),
        "root_path": root_path,
        "root_name": root_name,
        "managed_root_path": managed,
        "is_managed_root": not bool(root_path),
        "path_exists": path_exists,
        "git_branch": git_branch,
        "git_mode": git_mode,
        "instructions": str(row.get("instructions") or ""),
        "auto_docs": auto_docs,
        "default_flow": str(row.get("default_flow") or ""),
        "default_agent": str(row.get("default_agent") or ""),
        "doc_files": doc_files,
        "updated": int(row.get("updated") or 0),
    }
    if include_excerpts:
        out["doc_excerpts"] = excerpts
    return out


def get_line_context(
    db,
    line_id: str,
    *,
    include_excerpts: bool = False,
    store_root: Path | str | None = None,
) -> dict:
    clean_id = str(line_id or "").strip()
    if not clean_id:
        out = empty_context("", store_root=store_root)
        if include_excerpts:
            out["doc_excerpts"] = []
        return out
    row = db.execute("SELECT * FROM line_contexts WHERE line=?", (clean_id,)).fetchone()
    return _hydrate_context(dict(row) if row else None, clean_id, include_excerpts=include_excerpts, store_root=store_root)


def all_line_contexts(db, *, store_root: Path | str | None = None) -> dict[str, dict]:
    by_line = {
        r["line"]: r
        for r in rows(db, "SELECT * FROM line_contexts")
    }
    line_rows = rows(db, "SELECT id FROM lines")
    return {
        l["id"]: _hydrate_context(by_line.get(l["id"]), l["id"], include_excerpts=False, store_root=store_root)
        for l in line_rows
    }


def save_line_context(db, data: dict) -> dict:
    line_id = str(data.get("line") or "").strip()
    if not line_id:
        raise Problem("请指定组织线 / 项目")
    line_row = one(db, "SELECT id, name FROM lines WHERE id=?", (line_id,))
    existing = get_line_context(db, line_id)

    if "name" in data and data.get("name") is not None:
        new_name = str(data.get("name") or "").strip()
        if not new_name or len(new_name) > 60:
            raise Problem("请检查项目名称（1–60 字）")
        if new_name != line_row["name"]:
            dup = db.execute("SELECT id FROM lines WHERE name=? AND id!=?", (new_name, line_id)).fetchone()
            if dup:
                raise Problem("已存在同名项目，请换一个名称", 409)
            db.execute("UPDATE lines SET name=? WHERE id=?", (new_name, line_id))

    if "root_path" in data:
        root_path = validate_root_path(str(data.get("root_path") or ""))
    else:
        root_path = existing["root_path"]

    if "git_mode" in data and data.get("git_mode") is not None:
        git_mode = str(data.get("git_mode") or "direct").strip()
        if git_mode not in GIT_MODES:
            raise Problem("未知的目录并发模式")
    else:
        git_mode = existing["git_mode"]

    if "instructions" in data and data.get("instructions") is not None:
        instructions = str(data.get("instructions") or "")
        if len(instructions) > MAX_INSTRUCTIONS_CHARS:
            raise Problem(f"项目说明与默认指令最多 {MAX_INSTRUCTIONS_CHARS} 字")
        instructions = instructions.strip()
    else:
        instructions = existing["instructions"]

    if "auto_docs" in data:
        auto_docs = 1 if bool(data.get("auto_docs")) else 0
    else:
        auto_docs = 1 if existing["auto_docs"] else 0

    if "default_flow" in data and data.get("default_flow") is not None:
        default_flow = str(data.get("default_flow") or "").strip()
        if default_flow and default_flow not in FLOWS:
            raise Problem("未知的默认交付流程")
    else:
        default_flow = existing["default_flow"]

    if "default_agent" in data and data.get("default_agent") is not None:
        default_agent = str(data.get("default_agent") or "").strip()
        if default_agent and default_agent not in AGENTS:
            raise Problem("未知的默认执行引擎")
    else:
        default_agent = existing["default_agent"]

    stamp = now()
    db.execute(
        """INSERT INTO line_contexts(line,root_path,git_mode,instructions,auto_docs,default_flow,default_agent,updated)
           VALUES(?,?,?,?,?,?,?,?)
           ON CONFLICT(line) DO UPDATE SET
             root_path=excluded.root_path,
             git_mode=excluded.git_mode,
             instructions=excluded.instructions,
             auto_docs=excluded.auto_docs,
             default_flow=excluded.default_flow,
             default_agent=excluded.default_agent,
             updated=excluded.updated""",
        (line_id, root_path, git_mode, instructions, auto_docs, default_flow, default_agent, stamp),
    )
    return get_line_context(db, line_id)


def build_prompt_context(db, line_id: str, *, include_excerpts: bool = True) -> dict | None:
    clean_id = str(line_id or "").strip()
    if not clean_id:
        return None
    line_row = db.execute("SELECT id, name FROM lines WHERE id=?", (clean_id,)).fetchone()
    if not line_row:
        return None
    ctx = get_line_context(db, clean_id, include_excerpts=include_excerpts)
    if not ctx["root_path"] and not ctx["instructions"] and not ctx["default_flow"] and not ctx["default_agent"]:
        return None
    out = {
        "line": clean_id,
        "name": line_row["name"],
        "root_path": ctx["root_path"],
        "root_name": ctx["root_name"],
        "path_exists": ctx["path_exists"],
        "git_branch": ctx["git_branch"],
        "git_mode": ctx["git_mode"],
        "instructions": ctx["instructions"],
        "auto_docs": ctx["auto_docs"],
        "default_flow": ctx["default_flow"],
        "default_agent": ctx["default_agent"],
        "doc_files": ctx["doc_files"],
    }
    if include_excerpts:
        out["doc_excerpts"] = ctx.get("doc_excerpts") or []
    return out


def build_ad_hoc_prompt_context(root_path: str, *, line_id: str = "", line_name: str = "") -> dict | None:
    """Build a zero-config project context for a directory mentioned directly in a session or task."""
    clean = validate_root_path(root_path)
    if not clean:
        return None
    p = Path(clean)
    git_branch = detect_git_branch(p)
    doc_files, doc_excerpts = discover_project_docs(p, include_excerpts=True)
    return {
        "line": line_id,
        "name": line_name or p.name,
        "root_path": clean,
        "root_name": p.name,
        "path_exists": True,
        "git_branch": git_branch,
        "git_mode": "direct",
        "instructions": "",
        "auto_docs": True,
        "default_flow": "",
        "default_agent": "",
        "doc_files": doc_files,
        "doc_excerpts": doc_excerpts,
        "ad_hoc": True,
    }


def line_context_detail(db, line_id: str, *, store_root: Path | str | None = None) -> dict:
    clean_id = str(line_id or "").strip()
    line_row = one(db, "SELECT id, name, share, learn FROM lines WHERE id=?", (clean_id,))
    ctx = get_line_context(db, clean_id, include_excerpts=False, store_root=store_root)
    kb_count = db.execute("SELECT count(*) FROM knowledge_sources WHERE line=?", (clean_id,)).fetchone()[0]
    src_count = db.execute("SELECT count(*) FROM sources WHERE line=?", (clean_id,)).fetchone()[0]
    active_tasks = db.execute(
        "SELECT count(*) FROM tasks WHERE line=? AND status NOT IN ('done')",
        (clean_id,),
    ).fetchone()[0]
    return {
        "line": line_row,
        "context": ctx,
        "counts": {
            "knowledge_sources": int(kb_count),
            "sources": int(src_count),
            "active_tasks": int(active_tasks),
        },
    }


def _is_importable_project_dir(p: Path, home: Path, store_root_path: Path | None) -> str:
    try:
        resolved = validate_root_path(str(p))
    except Problem:
        return ""
    rp = Path(resolved)
    if rp == home:
        return ""
    if rp.parent == home and rp.name in _EXCLUDED_HOME_SUBS:
        return ""
    if ".runtime" in rp.parts:
        return ""
    if rp.name.startswith(("apliot-job-", "apliot-scratch-")):
        return ""
    if store_root_path and _is_under(rp, store_root_path):
        return ""
    if not _is_under(rp, home):
        if _is_under(rp, Path("/tmp")) or _is_under(rp, Path("/private/tmp")) or _is_under(rp, Path("/private/var/folders")) or _is_under(rp, Path("/var/folders")):
            return ""
    return resolved


def discover_external_projects(
    db,
    *,
    store_root: Path | str | None = None,
    home_dir: Path | str | None = None,
) -> list[dict]:
    """Read-only discovery of local projects registered in Claude Code, Codex, and Antigravity."""
    home = Path(home_dir).expanduser().resolve() if home_dir else Path.home().resolve()
    store_root_path = Path(store_root).resolve() if store_root else None
    existing_roots: dict[str, str] = {}
    for r in rows(db, "SELECT line, root_path FROM line_contexts WHERE root_path!=''"):
        try:
            existing_roots[str(Path(r["root_path"]).resolve())] = r["line"]
        except OSError:
            existing_roots[r["root_path"]] = r["line"]

    candidates: dict[str, dict] = {}
    rank_counter = 0

    def register(raw_path: str, source: str, custom_name: str = "", recency: float = 0.0) -> None:
        nonlocal rank_counter
        if not raw_path:
            return
        canonical = _is_importable_project_dir(Path(raw_path), home, store_root_path)
        if not canonical:
            return
        rank_counter += 1
        rec = candidates.get(canonical)
        if rec is None:
            p = Path(canonical)
            rec = {
                "root_path": canonical,
                "name": custom_name.strip()[:60] if custom_name.strip() else p.name,
                "custom_name": custom_name.strip()[:60],
                "sources": [],
                "recency": recency or float(100000 - rank_counter),
            }
            candidates[canonical] = rec
        if source not in rec["sources"]:
            rec["sources"].append(source)
        if custom_name.strip() and not rec["custom_name"]:
            rec["custom_name"] = custom_name.strip()[:60]
            rec["name"] = rec["custom_name"]
        if recency > rec["recency"]:
            rec["recency"] = recency

    # 1. Antigravity conversation workspaces (read-only metadata only, no message bodies)
    agy_db = home / ".gemini" / "antigravity" / "conversation_summaries.db"
    if agy_db.is_file():
        con = None
        try:
            con = sqlite3.connect(f"file:{agy_db}?mode=ro", uri=True, timeout=1.0)
            q = con.execute(
                "SELECT workspace_uris, MAX(last_modified_time) AS ts FROM conversation_summaries "
                "WHERE workspace_uris != '' GROUP BY workspace_uris ORDER BY ts DESC LIMIT 80"
            ).fetchall()
            for idx, (uris_raw, _ts) in enumerate(q):
                try:
                    uris = json.loads(uris_raw)
                except ValueError:
                    continue
                if not isinstance(uris, list):
                    continue
                for u in uris:
                    if not isinstance(u, str) or not u.startswith("file://"):
                        continue
                    parsed = urllib.parse.urlsplit(u)
                    fs_path = urllib.parse.unquote(parsed.path or "")
                    if fs_path:
                        register(fs_path, "antigravity", recency=float(90000 - idx))
        except (sqlite3.Error, OSError):
            pass
        finally:
            if con is not None:
                con.close()

    # 2. Codex (.codex-global-state.json + config.toml)
    codex_state = home / ".codex" / ".codex-global-state.json"
    if codex_state.is_file():
        try:
            g = json.loads(codex_state.read_text(encoding="utf-8", errors="replace"))
            if isinstance(g, dict):
                lp = g.get("local-projects")
                if isinstance(lp, dict):
                    for entry in lp.values():
                        if not isinstance(entry, dict):
                            continue
                        cname = str(entry.get("name") or "").strip()
                        updated_ts = float(entry.get("updatedAt") or entry.get("createdAt") or 0) / 1000.0
                        for rp in (entry.get("rootPaths") or []):
                            if isinstance(rp, str):
                                register(rp, "codex", custom_name=cname, recency=updated_ts)
                for k, v in g.items():
                    if (k.endswith("electron-saved-workspace-roots") or k.endswith("active-workspace-roots")) and isinstance(v, list):
                        for rp in v:
                            if isinstance(rp, str):
                                register(rp, "codex")
        except (OSError, ValueError):
            pass

    codex_toml = home / ".codex" / "config.toml"
    if codex_toml.is_file():
        try:
            try:
                import tomllib
                parsed_toml = tomllib.loads(codex_toml.read_text(encoding="utf-8", errors="replace"))
                for rp in (parsed_toml.get("projects") or {}).keys():
                    register(str(rp), "codex")
            except ImportError:
                pass
        except OSError:
            pass

    # 3. Claude Code (~/.claude.json)
    claude_json = home / ".claude.json"
    if claude_json.is_file():
        try:
            cd = json.loads(claude_json.read_text(encoding="utf-8", errors="replace"))
            projs = cd.get("projects") if isinstance(cd, dict) else None
            if isinstance(projs, dict):
                for rp in projs.keys():
                    register(str(rp), "claude")
        except (OSError, ValueError):
            pass

    src_order = {"antigravity": 0, "codex": 1, "claude": 2}
    out: list[dict] = []
    for canonical, rec in candidates.items():
        p = Path(canonical)
        doc_files, _ = discover_project_docs(p, include_excerpts=False)
        git_branch = detect_git_branch(p)
        sources = sorted(rec["sources"], key=lambda s: src_order.get(s, 9))
        imported_line = existing_roots.get(canonical, "")
        out.append({
            "root_path": canonical,
            "name": rec["name"] or p.name,
            "sources": sources,
            "git_branch": git_branch,
            "doc_count": len(doc_files),
            "already_imported": bool(imported_line),
            "imported_line": imported_line,
            "_recency": rec["recency"],
        })

    out.sort(key=lambda x: (x["already_imported"], -len(x["sources"]), -x["_recency"], x["name"].lower()))
    for item in out:
        item.pop("_recency", None)
    return out[:30]


def import_external_projects(db, items: list[dict]) -> dict:
    """Import selected external project directories as zero-config Apliot lines."""
    from .store import uid

    if not isinstance(items, list) or not items:
        raise Problem("请至少选择一个要导入的项目")

    existing_roots: set[str] = set()
    for r in rows(db, "SELECT root_path FROM line_contexts WHERE root_path!=''"):
        try:
            existing_roots.add(str(Path(r["root_path"]).resolve()))
        except OSError:
            existing_roots.add(r["root_path"])
    existing_names = {r["name"] for r in rows(db, "SELECT name FROM lines")}

    imported: list[dict] = []
    skipped: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_root = str(item.get("root_path") or "").strip()
        if not raw_root:
            continue
        canonical = validate_root_path(raw_root)
        if canonical in existing_roots:
            skipped.append(canonical)
            continue
        p = Path(canonical)
        base_name = str(item.get("name") or p.name).strip()[:50] or p.name[:50]
        cand_name = base_name
        if cand_name in existing_names:
            parent_lbl = f"{base_name} ({p.parent.name})"[:60]
            if parent_lbl not in existing_names:
                cand_name = parent_lbl
            else:
                n = 2
                while f"{base_name} #{n}"[:60] in existing_names:
                    n += 1
                cand_name = f"{base_name} #{n}"[:60]
        lid = uid()
        db.execute("INSERT INTO lines(id, name) VALUES(?, ?)", (lid, cand_name))
        ctx = save_line_context(
            db,
            {"line": lid, "name": cand_name, "root_path": canonical, "git_mode": "direct", "auto_docs": True},
        )
        existing_roots.add(canonical)
        existing_names.add(cand_name)
        imported.append({"id": lid, "name": cand_name, "context": ctx})
    return {"imported": imported, "skipped": skipped}


def delete_line(db, line_id: str, *, force: bool = True) -> dict:
    """Delete a custom project/org line cleanly (optionally stopping active tasks)."""
    clean_id = str(line_id or "").strip()
    if not clean_id:
        raise Problem("请指定要删除的项目")
    if clean_id == "personal":
        raise Problem("默认项目「个人工作」不可删除", 400)
    line_row = one(db, "SELECT id, name FROM lines WHERE id=?", (clean_id,))
    active_task_ids = [
        r[0]
        for r in db.execute(
            "SELECT id FROM tasks WHERE line=? AND status IN ('running', 'queued', 'publishing', 'remote')",
            (clean_id,),
        ).fetchall()
    ]
    if active_task_ids and not force:
        raise Problem("该项目仍有进行中任务，请先暂停或完成后再删除", 409)

    task_ids = [r[0] for r in db.execute("SELECT id FROM tasks WHERE line=?", (clean_id,)).fetchall()]
    cand_ids = [r[0] for r in db.execute("SELECT id FROM candidates WHERE line=?", (clean_id,)).fetchall()]
    thread_ids = [r[0] for r in db.execute("SELECT id FROM agent_threads WHERE line=?", (clean_id,)).fetchall()]
    src_ids = [r[0] for r in db.execute("SELECT id FROM sources WHERE line=?", (clean_id,)).fetchall()]
    wf_ids = [r[0] for r in db.execute("SELECT id FROM workflows WHERE line=?", (clean_id,)).fetchall()]

    db.execute("DELETE FROM knowledge_exports WHERE note IN (SELECT id FROM notes WHERE line=?)", (clean_id,))
    if src_ids:
        db.execute("DELETE FROM knowledge_exports WHERE source IN (SELECT id FROM knowledge_sources WHERE line=?)", (clean_id,))
    db.execute(
        "DELETE FROM refs WHERE task IN (SELECT id FROM tasks WHERE line=?) OR note IN (SELECT id FROM notes WHERE line=?)",
        (clean_id, clean_id),
    )

    for tid in task_ids:
        for tbl in ("steps", "events", "deliveries", "releases", "observations", "trials", "forecasts", "feedback", "callbacks"):
            db.execute(f"DELETE FROM {tbl} WHERE task=?", (tid,))
        db.execute("DELETE FROM task_context_cards WHERE task=?", (tid,))
        db.execute("DELETE FROM task_links WHERE src_task=? OR dst_task=?", (tid, tid))
        db.execute("DELETE FROM task_artifacts WHERE task=?", (tid,))
        db.execute(
            "DELETE FROM meta WHERE key IN (?, ?, ?, ?, ?, ?, ?)",
            (f"task_mode:{tid}", f"task_phases:{tid}", f"task_params:{tid}", f"ack:task:{tid}", f"archive:task:{tid}", f"pin:task:{tid}", f"pin:candidate:{tid}"),
        )

    db.execute("DELETE FROM trials WHERE lesson IN (SELECT id FROM tips WHERE line=?)", (clean_id,))
    for cid in cand_ids:
        db.execute("DELETE FROM triage WHERE candidate=?", (cid,))
        db.execute("DELETE FROM meta WHERE key IN (?, ?, ?)", (f"archive:candidate:{cid}", f"pin:candidate:{cid}", f"task_params:{cid}"))
    for thid in thread_ids:
        db.execute("DELETE FROM meta WHERE key IN (?, ?)", (f"archive:thread:{thid}", f"pin:thread:{thid}"))

    db.execute("DELETE FROM meta WHERE key IN (?, ?)", (f"office_layout:{clean_id}", f"pin:line:{clean_id}"))
    db.execute("DELETE FROM meta WHERE key LIKE ?", (f"shared:{clean_id}:%",))

    db.execute(
        "DELETE FROM weekly_packets WHERE source IN (SELECT id FROM sources WHERE line=?) OR candidate IN (SELECT id FROM candidates WHERE line=?)",
        (clean_id, clean_id),
    )
    if wf_ids:
        db.execute("DELETE FROM weekly_bindings WHERE workflow IN (SELECT id FROM workflows WHERE line=?)", (clean_id,))
    for sid in src_ids:
        db.execute("DELETE FROM incoming WHERE source=?", (sid,))
        db.execute("DELETE FROM weekly_bindings WHERE source=?", (sid,))

    db.execute("DELETE FROM task_links WHERE line=?", (clean_id,))
    db.execute("DELETE FROM task_context_cards WHERE line=?", (clean_id,))
    db.execute("DELETE FROM task_artifacts WHERE line=?", (clean_id,))
    db.execute("DELETE FROM agent_messages WHERE thread IN (SELECT id FROM agent_threads WHERE line=?)", (clean_id,))
    db.execute("DELETE FROM agent_threads WHERE line=?", (clean_id,))
    db.execute("DELETE FROM schedule_runs WHERE schedule_id IN (SELECT id FROM schedules WHERE line=?)", (clean_id,))
    db.execute("DELETE FROM schedules WHERE line=?", (clean_id,))
    db.execute("DELETE FROM workflows WHERE line=?", (clean_id,))
    db.execute("DELETE FROM tips WHERE line=?", (clean_id,))
    db.execute("DELETE FROM notes WHERE line=?", (clean_id,))
    db.execute("DELETE FROM tasks WHERE line=?", (clean_id,))
    db.execute("DELETE FROM candidates WHERE line=?", (clean_id,))
    db.execute("DELETE FROM knowledge_sources WHERE line=?", (clean_id,))
    db.execute("DELETE FROM sources WHERE line=?", (clean_id,))
    db.execute("DELETE FROM targets WHERE line=?", (clean_id,))
    db.execute("DELETE FROM goal_specs WHERE goal IN (SELECT id FROM goals WHERE line=?)", (clean_id,))
    db.execute("DELETE FROM goals WHERE line=?", (clean_id,))
    db.execute("DELETE FROM line_contexts WHERE line=?", (clean_id,))
    db.execute("DELETE FROM meta WHERE key=?", (f"line_last_exec:{clean_id}",))
    db.execute("DELETE FROM lines WHERE id=?", (clean_id,))
    return {
        "ok": True,
        "deleted": clean_id,
        "name": line_row["name"],
        "stopped_task_ids": active_task_ids,
        "deleted_tasks": len(task_ids),
        "deleted_threads": len(thread_ids),
    }


_LIST_IGNORE_DIRS = frozenset({
    ".git", ".hg", ".svn", ".runtime", ".venv", "venv", "node_modules",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "dist", "build", ".next", ".nuxt", ".output", ".cache", "target",
    "Pods", ".gradle", ".idea", ".vscode", "DerivedData", "coverage",
})


def list_line_files(db, lid: str, query: str = "", limit: int = 24, *, store_root: Path | None = None) -> dict:
    """List matching project files/dirs under a line's configured root_path for @ Mentions."""
    clean_id = str(lid or "").strip()
    if not clean_id:
        return {"line": "", "root_path": "", "items": []}
    row = db.execute("SELECT root_path FROM line_contexts WHERE line=?", (clean_id,)).fetchone()
    raw_root = str((row["root_path"] if isinstance(row, sqlite3.Row) else row[0]) or "").strip() if row else ""
    if not raw_root:
        return {"line": clean_id, "root_path": "", "items": []}
    try:
        root = Path(raw_root).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return {"line": clean_id, "root_path": "", "items": []}
    if not root.exists() or not root.is_dir():
        return {"line": clean_id, "root_path": raw_root, "items": []}

    q = str(query or "").strip().lower()
    cap = max(1, min(60, int(limit or 24)))
    scored: list[tuple[int, int, str, dict]] = []
    scanned = 0
    max_scan = 2500

    for dirpath, dirnames, filenames in os.walk(str(root), topdown=True, followlinks=False):
        cur = Path(dirpath)
        try:
            rel_dir = cur.relative_to(root)
        except ValueError:
            dirnames[:] = []
            continue
        depth = 0 if rel_dir == Path(".") else len(rel_dir.parts)
        dirnames[:] = sorted(
            d for d in dirnames
            if d and not d.startswith(".") and d not in _LIST_IGNORE_DIRS and depth < 4
        )
        for d in dirnames:
            scanned += 1
            if scanned > max_scan:
                break
            rel_str = (rel_dir / d).as_posix() if depth else d
            low_path = rel_str.lower()
            low_name = d.lower()
            if q:
                if low_name == q:
                    rank = 1
                elif low_name.startswith(q):
                    rank = 2
                elif q in low_name:
                    rank = 3
                elif q in low_path:
                    rank = 4
                else:
                    continue
            else:
                if depth > 1:
                    continue
                rank = 2 + depth
            scored.append((rank, depth, low_path, {"path": rel_str, "name": d, "is_dir": True}))
        if scanned > max_scan:
            break
        for fn in sorted(filenames):
            if not fn or fn == ".DS_Store" or (fn.startswith(".") and not q):
                continue
            scanned += 1
            if scanned > max_scan:
                break
            rel_str = (rel_dir / fn).as_posix() if depth else fn
            low_path = rel_str.lower()
            low_name = fn.lower()
            if q:
                if low_name == q:
                    rank = 0
                elif low_name.startswith(q):
                    rank = 1
                elif q in low_name:
                    rank = 2
                elif q in low_path:
                    rank = 3
                else:
                    continue
            else:
                rank = depth
            scored.append((rank, depth, low_path, {"path": rel_str, "name": fn, "is_dir": False}))
        if scanned > max_scan:
            break

    scored.sort(key=lambda x: (x[0], x[1], len(x[2]), x[2]))
    return {
        "line": clean_id,
        "root_path": str(root),
        "items": [it for _, _, _, it in scored[:cap]],
    }


_TREE_IGNORE_NAMES = frozenset({
    ".DS_Store",
    "Thumbs.db",
    "__pycache__",
    ".git",
    "node_modules",
    ".venv",
    "venv",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".next",
    ".nuxt",
    "DerivedData",
})

_SECRET_FILE_NAMES = frozenset({
    ".env",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    "credentials.json",
    "auth.json",
    ".netrc",
    ".npmrc",
    ".pypirc",
})

_SECRET_FILE_EXTS = frozenset({".pem", ".key", ".p12", ".pfx", ".jks", ".keystore"})


def _is_secret_workspace_file(path: Path) -> bool:
    name = path.name.lower()
    if name in _SECRET_FILE_NAMES:
        return True
    if name.startswith(".env.") and name not in (".env.example", ".env.sample", ".env.template"):
        return True
    if path.suffix.lower() in _SECRET_FILE_EXTS:
        return True
    return False


def _resolve_line_root(db, lid: str) -> tuple[str, Path | None, str]:
    clean_id = str(lid or "").strip()
    if not clean_id:
        return ("", None, "")
    row = db.execute("SELECT root_path FROM line_contexts WHERE line=?", (clean_id,)).fetchone()
    raw_root = str((row["root_path"] if isinstance(row, sqlite3.Row) else row[0]) or "").strip() if row else ""
    if not raw_root:
        return (clean_id, None, "")
    try:
        root = Path(raw_root).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return (clean_id, None, raw_root)
    if not root.exists() or not root.is_dir():
        return (clean_id, None, raw_root)
    return (clean_id, root, str(root))


def _resolve_workspace_entry(root: Path, rel_path: str) -> tuple[Path, str]:
    raw = str(rel_path or "").replace("\\", "/").strip().strip("/")
    if not raw:
        return (root, "")
    parts = [p for p in raw.split("/") if p]
    if any(p in (".", "..") for p in parts):
        raise Problem("非法工作区路径", 400)
    candidate = root.joinpath(*parts)
    if candidate.is_symlink():
        raise Problem("不支持直接访问符号链接文件", 403)
    try:
        resolved = candidate.resolve()
    except OSError as exc:
        raise Problem(f"无法读取路径：{exc}", 400) from exc
    if not _is_under(resolved, root):
        raise Problem("路径超出当前工作区目录范围", 403)
    norm_rel = resolved.relative_to(root).as_posix() if resolved != root else ""
    return (resolved, norm_rel)


def list_line_tree(
    db,
    lid: str,
    rel_dir: str = "",
    *,
    store_root: Path | None = None,
    include_abs: bool = True,
    limit: int = 200,
) -> dict:
    """List one directory level under a project line's bound root_path for the right-hand Workspace file tree."""
    from . import artifacts as _artifacts

    clean_id, root, raw_root = _resolve_line_root(db, lid)
    if not root:
        return {
            "line": clean_id,
            "root_name": Path(raw_root).name if raw_root else "",
            "root_path": raw_root if include_abs else "",
            "path": "",
            "entries": [],
            "truncated": False,
        }

    target, norm_rel = _resolve_workspace_entry(root, rel_dir)
    if not target.exists() or not target.is_dir():
        raise Problem("目录不存在", 404)

    cap = max(20, min(400, int(limit or 200)))
    dirs: list[dict] = []
    files: list[dict] = []
    try:
        children = list(target.iterdir())
    except OSError as exc:
        raise Problem(f"无法读取目录：{exc}", 403) from exc

    for child in children:
        name = child.name
        if not name or name in _TREE_IGNORE_NAMES:
            continue
        if child.is_symlink():
            continue
        try:
            st = child.stat()
            resolved = child.resolve()
        except OSError:
            continue
        if not _is_under(resolved, root):
            continue
        c_rel = resolved.relative_to(root).as_posix()
        if child.is_dir():
            entry = {
                "name": name,
                "path": c_rel,
                "is_dir": True,
                "kind": "dir",
                "size": 0,
                "mtime": int(st.st_mtime),
            }
            if include_abs:
                entry["abs_path"] = str(resolved)
            dirs.append(entry)
        elif child.is_file():
            mime, kind, previewable = _artifacts.classify_file(resolved)
            if _is_secret_workspace_file(resolved):
                previewable = False
            entry = {
                "name": name,
                "path": c_rel,
                "is_dir": False,
                "kind": kind,
                "mime": mime,
                "size": int(st.st_size),
                "mtime": int(st.st_mtime),
                "previewable": previewable,
            }
            if include_abs:
                entry["abs_path"] = str(resolved)
            files.append(entry)

    dirs.sort(key=lambda x: x["name"].lower())
    files.sort(key=lambda x: x["name"].lower())
    combined = dirs + files
    truncated = len(combined) > cap
    return {
        "line": clean_id,
        "root_name": root.name,
        "root_path": str(root) if include_abs else "",
        "path": norm_rel,
        "entries": combined[:cap],
        "truncated": truncated,
    }


def _normalize_preview_rel_path(root: Path, raw_path: str) -> str:
    """Normalize a workspace-relative, absolute, or file:// path into a root-relative path."""
    from urllib.parse import unquote as _unquote, urlparse as _urlparse

    s = str(raw_path or "").strip()
    if not s:
        return ""
    if s.lower().startswith("file://"):
        parsed = _urlparse(s)
        s = _unquote(parsed.path or "")
        if len(s) >= 3 and s[0] == "/" and s[2] == ":" and s[1].isalpha():
            s = s[1:]
    s = s.replace("\\", "/")
    if s.startswith("/"):
        try:
            cand = Path(s).expanduser().resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise Problem(f"无法解析路径：{exc}", 400) from exc
        if not _is_under(cand, root):
            raise Problem("路径超出当前工作区目录范围", 403)
        return cand.relative_to(root).as_posix() if cand != root else ""
    return s


def _read_line_window(
    target: Path,
    focus_start: int,
    focus_end: int,
    max_bytes: int,
) -> tuple[str, int, int, int, bool]:
    """Read a UTF-8 text window around [focus_start, focus_end] (1-based) bounded by max_bytes."""
    win_start = max(1, focus_start - 80)
    win_end_goal = max(focus_end + 120, win_start + 220)
    chunks: list[str] = []
    acc_bytes = 0
    actual_start = 0
    actual_end = 0
    total_lines = 0
    size = int(target.stat().st_size)
    count_rest = size <= 4 * 1024 * 1024
    with target.open("rb") as fh:
        for idx, raw_line in enumerate(fh, 1):
            total_lines = idx
            if idx < win_start:
                continue
            if idx > win_end_goal:
                if not count_rest:
                    break
                continue
            line_txt = raw_line.decode("utf-8", errors="replace")
            line_bytes = len(line_txt.encode("utf-8"))
            if acc_bytes + line_bytes > max_bytes and idx > focus_end:
                if not count_rest:
                    break
                continue
            if acc_bytes + line_bytes > max_bytes and chunks:
                # Never exceed max_bytes; stop accumulating once budget reached.
                if not count_rest:
                    break
                continue
            if actual_start == 0:
                actual_start = idx
            actual_end = idx
            chunks.append(line_txt)
            acc_bytes += line_bytes
    if not chunks:
        # Target line beyond EOF: fall back to tail window of file.
        raw = target.read_bytes()
        tail = raw[-max_bytes:]
        text = tail.decode("utf-8", errors="replace")
        tail_lines = text.splitlines()
        actual_end = total_lines or len(tail_lines)
        actual_start = max(1, actual_end - len(tail_lines) + 1)
        return (text, actual_start, actual_end, total_lines, actual_start > 1)
    text = "".join(chunks)
    if text.endswith("\r\n"):
        text = text[:-2]
    elif text.endswith("\n"):
        text = text[:-1]
    windowed = actual_start > 1 or (total_lines > actual_end)
    return (text, actual_start, actual_end, total_lines, windowed)


def preview_line_file(
    db,
    lid: str,
    rel_path: str,
    *,
    store_root: Path | None = None,
    include_abs: bool = True,
    line_start: int = 0,
    line_end: int = 0,
) -> dict:
    """Read-only safe preview payload for a file inside a project line's bound root_path."""
    import csv
    import io
    from urllib.parse import quote as _quote
    from . import artifacts as _artifacts

    clean_id, root, _ = _resolve_line_root(db, lid)
    if not root:
        raise Problem("当前项目尚未绑定本地工作目录", 404)
    normalized_input = _normalize_preview_rel_path(root, rel_path)
    target, norm_rel = _resolve_workspace_entry(root, normalized_input)
    if not norm_rel or not target.exists() or not target.is_file():
        raise Problem("文件不存在", 404)
    if _is_secret_workspace_file(target):
        raise Problem("敏感凭证文件不支持直接预览", 403)

    st = target.stat()
    size = int(st.st_size)
    mime, kind, _ = _artifacts.classify_file(target)
    raw_url = f"/api/line/file-raw?line={_quote(clean_id)}&path={_quote(norm_rel)}"
    dl_url = f"{raw_url}&download=1"
    meta: dict = {
        "id": f"ws:{clean_id}:{norm_rel}",
        "line": clean_id,
        "rel_path": norm_rel,
        "name": target.name,
        "mime": mime,
        "kind": kind,
        "size": size,
        "updated": int(st.st_mtime),
        "is_workspace_file": True,
        "raw_url": raw_url,
        "download_url": dl_url,
    }
    if include_abs:
        meta["abs_path"] = str(target)

    if kind == "image":
        return {"meta": meta, "kind": "image", "url": raw_url}

    focus_start = max(0, int(line_start or 0))
    focus_end = max(focus_start, int(line_end or 0)) if focus_start > 0 else 0

    if kind in ("table", "markdown", "code", "text"):
        if kind != "table" and focus_start > 0 and size > _artifacts.MAX_PREVIEW_TEXT_BYTES:
            text, actual_start, actual_end, total_lines, windowed = _read_line_window(
                target, focus_start, focus_end, _artifacts.MAX_PREVIEW_TEXT_BYTES
            )
            return {
                "meta": meta,
                "kind": kind,
                "ext": target.suffix.lower().lstrip("."),
                "content": text,
                "truncated": windowed,
                "windowed": windowed,
                "start_line": actual_start,
                "end_line": actual_end,
                "total_lines": total_lines,
                "focus_start": focus_start,
                "focus_end": focus_end,
            }
        raw = target.read_bytes()[: _artifacts.MAX_PREVIEW_TEXT_BYTES + 1]
        truncated = len(raw) > _artifacts.MAX_PREVIEW_TEXT_BYTES
        if truncated:
            raw = raw[: _artifacts.MAX_PREVIEW_TEXT_BYTES]
        text = raw.decode("utf-8", errors="replace")
        if kind == "table":
            delim = "\t" if target.suffix.lower() == ".tsv" else ","
            reader = csv.reader(io.StringIO(text), delimiter=delim)
            all_rows: list[list[str]] = []
            for idx, r in enumerate(reader):
                if idx > _artifacts.MAX_PREVIEW_ROWS:
                    truncated = True
                    break
                all_rows.append(r)
            headers = all_rows[0] if all_rows else []
            body_rows = all_rows[1:] if len(all_rows) > 1 else []
            return {
                "meta": meta,
                "kind": "table",
                "headers": headers,
                "rows": body_rows,
                "truncated": truncated,
            }
        line_count = len(text.splitlines()) if text else 0
        payload = {
            "meta": meta,
            "kind": kind,
            "ext": target.suffix.lower().lstrip("."),
            "content": text,
            "truncated": truncated,
            "windowed": False,
            "start_line": 1,
            "end_line": line_count,
            "total_lines": line_count if not truncated else 0,
        }
        if focus_start > 0:
            payload["focus_start"] = focus_start
            payload["focus_end"] = focus_end
        return payload

    return {"meta": meta, "kind": "binary", "download_url": dl_url}


def load_line_file_raw(
    db,
    lid: str,
    rel_path: str,
    *,
    store_root: Path | None = None,
) -> tuple[bytes, str, str, bool]:
    """Read raw bytes of a non-secret workspace file for image display or download."""
    from . import artifacts as _artifacts

    _, root, _ = _resolve_line_root(db, lid)
    if not root:
        raise Problem("当前项目尚未绑定本地工作目录", 404)
    target, norm_rel = _resolve_workspace_entry(root, rel_path)
    if not norm_rel or not target.exists() or not target.is_file():
        raise Problem("文件不存在", 404)
    if _is_secret_workspace_file(target):
        raise Problem("敏感凭证文件不支持直接下载", 403)
    if target.stat().st_size > 25 * 1024 * 1024:
        raise Problem("文件超过 25MB，请直接在本地 Finder 打开", 413)
    mime, _, _ = _artifacts.classify_file(target)
    force_att = (mime in _artifacts._FORCE_ATTACHMENT_MIMES) or (mime not in _artifacts._INLINE_SAFE_MIMES)
    return (target.read_bytes(), mime, target.name, force_att)


NATIVE_OPEN_EXTS = frozenset({
    ".xcodeproj",
    ".xcworkspace",
    ".playground",
    ".app",
    ".command",
    ".pkg",
    ".dmg",
})


def open_line_local_entry(
    db,
    lid: str,
    rel_path: str,
    *,
    reveal: bool = False,
    store_root: Path | None = None,
) -> dict:
    """Safely open a whitelisted macOS/Linux bundle or launcher (or reveal an entry) inside a bound project root."""
    import shutil
    import subprocess
    import sys

    clean_id = str(lid or "").strip()
    root: Path | None = None
    if clean_id:
        clean_id, root, _ = _resolve_line_root(db, clean_id)
    if not root:
        raw_s = str(rel_path or "").strip()
        if raw_s.lower().startswith("file://") or raw_s.startswith("/"):
            best_len = -1
            for row in db.execute("SELECT line FROM line_contexts WHERE root_path != '' ORDER BY line").fetchall():
                row_lid = str(row["line"] if isinstance(row, sqlite3.Row) else row[0])
                cand_id, cand_root, _ = _resolve_line_root(db, row_lid)
                if not cand_root:
                    continue
                try:
                    _normalize_preview_rel_path(cand_root, raw_s)
                except Problem:
                    continue
                rlen = len(str(cand_root))
                if rlen > best_len:
                    best_len = rlen
                    clean_id, root = cand_id, cand_root
    if not root:
        raise Problem("当前项目尚未绑定本地工作目录", 404)

    normalized_input = _normalize_preview_rel_path(root, rel_path)
    target, norm_rel = _resolve_workspace_entry(root, normalized_input)
    if not target.exists():
        raise Problem("目标路径不存在", 404)
    if target.is_file() and _is_secret_workspace_file(target):
        raise Problem("敏感凭证文件不支持直接打开", 403)

    ext = target.suffix.lower()
    if not reveal and ext not in NATIVE_OPEN_EXTS:
        raise Problem("该文件类型不支持一键唤起外部应用，请使用右侧预览或 Finder 显示", 403)

    if sys.platform == "darwin":
        cmd = ["/usr/bin/open", "-R", str(target)] if reveal else ["/usr/bin/open", str(target)]
    elif sys.platform.startswith("linux"):
        opener = shutil.which("xdg-open")
        if not opener:
            raise Problem("当前系统未找到 xdg-open", 501)
        cmd = [opener, str(target.parent if reveal else target)]
    else:
        raise Problem("当前系统暂不支持该操作", 501)

    try:
        subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        raise Problem(f"无法唤起系统应用：{exc}", 500) from exc

    return {
        "ok": True,
        "line": clean_id,
        "rel_path": norm_rel,
        "name": target.name,
        "mode": "reveal" if reveal else "open",
    }
