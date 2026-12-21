"""Cross-agent skill discovery, symlink synchronization, creation, and line-scoped prompt context."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time

from .store import Problem, field, rows

AGENT_ORDER = ("agents", "codex", "claude", "antigravity")
CANONICAL_PRIORITY = ("agents", "codex", "claude", "antigravity", "project")
AGENT_LABELS = {
    "agents": {"label": "通用 (.agents)", "short": "Agents"},
    "codex": {"label": "Codex", "short": "Codex"},
    "claude": {"label": "Claude", "short": "Claude"},
    "antigravity": {"label": "Antigravity", "short": "Antigravity"},
    "project": {"label": "项目内 (skills/)", "short": "项目内"},
}

RECENT_SKILLS_KEY = "skills:recent"
MAX_RECENT_SKILLS = 24
BUILTIN_SLASH_COMMANDS = frozenset({"plan", "goal", "schedule", "ask", "review", "compact", "stop"})

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_SLASH_SKILL_RE = re.compile(r"(?:^|[\s(（\[【])\/([A-Za-z0-9][A-Za-z0-9_-]{0,63})(?![A-Za-z0-9_\/-])")
_LIST_READ_BYTES = 8192
_MAX_BODY_BYTES = 64 * 1024


def skills_home(home_dir: Path | str | None = None) -> Path:
    """Resolve user home directory, honoring APLIOT_SKILLS_HOME for test isolation."""
    if home_dir is not None:
        return Path(home_dir).expanduser()
    override = str(os.environ.get("APLIOT_SKILLS_HOME") or "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home()


def _global_roots(home: Path) -> dict[str, Path]:
    return {
        "agents": home / ".agents" / "skills",
        "codex": home / ".codex" / "skills",
        "claude": home / ".claude" / "skills",
        "antigravity": home / ".gemini" / "config" / "skills",
    }


def _project_roots(root_path: Path) -> dict[str, Path]:
    return {
        "agents": root_path / ".agents" / "skills",
        "codex": root_path / ".codex" / "skills",
        "claude": root_path / ".claude" / "skills",
        "antigravity": root_path / ".gemini" / "skills",
        "project": root_path / "skills",
    }


def _scope_roots(db, home: Path) -> tuple[dict[str, Path], list[dict]]:
    """Return global roots and list of project descriptors with their skill roots."""
    global_roots = _global_roots(home)
    projects: list[dict] = []
    line_rows = rows(
        db,
        """SELECT l.id, l.name, lc.root_path
           FROM lines l
           JOIN line_contexts lc ON lc.line = l.id
           WHERE trim(lc.root_path) != ''
           ORDER BY l.name""",
    )
    for row in line_rows:
        raw_root = str(row.get("root_path") or "").strip()
        if not raw_root:
            continue
        try:
            rp = Path(raw_root).expanduser()
            if not rp.is_dir():
                continue
        except OSError:
            continue
        projects.append(
            {
                "line": row["id"],
                "line_name": row["name"],
                "root_path": str(rp),
                "roots": _project_roots(rp),
            }
        )
    return global_roots, projects


def _find_skill_md(directory: Path) -> Path | None:
    for fname in ("SKILL.md", "skill.md"):
        cand = directory / fname
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def _strip_quotes(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1]
    return s


def _fold_block(lines: list[str], style: str) -> str:
    if not lines:
        return ""
    indents = [len(ln) - len(ln.lstrip(" ")) for ln in lines if ln.strip()]
    min_indent = min(indents) if indents else 0
    stripped = [ln[min_indent:] if len(ln) >= min_indent else "" for ln in lines]
    if style.startswith(">"):
        paragraphs: list[str] = []
        buf: list[str] = []
        for ln in stripped:
            if not ln.strip():
                if buf:
                    paragraphs.append(" ".join(buf))
                    buf = []
            else:
                buf.append(ln.strip())
        if buf:
            paragraphs.append(" ".join(buf))
        return "\n".join(paragraphs).strip()
    return "\n".join(stripped).strip()


def parse_frontmatter(text: str, fallback_slug: str = "") -> dict[str, str]:
    """Parse YAML frontmatter (single-line, quoted, and >/| block scalars) and body."""
    raw = str(text or "")
    if raw.startswith("\ufeff"):
        raw = raw[1:]
    lines = raw.splitlines()
    name = ""
    description = ""
    body_start = 0

    if lines and lines[0].strip() == "---":
        end_idx = None
        for i in range(1, len(lines)):
            if lines[i].strip() in ("---", "..."):
                end_idx = i
                break
        if end_idx is not None:
            fm_lines = lines[1:end_idx]
            body_start = end_idx + 1
            i = 0
            while i < len(fm_lines):
                ln = fm_lines[i]
                m = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", ln)
                if not m:
                    i += 1
                    continue
                key = m.group(1).strip().lower()
                val = m.group(2).strip()
                if val in (">", "|", ">-", "|-"):
                    block: list[str] = []
                    j = i + 1
                    while j < len(fm_lines):
                        nxt = fm_lines[j]
                        if nxt.strip() == "" or nxt.startswith((" ", "\t")):
                            block.append(nxt)
                            j += 1
                        else:
                            break
                    parsed_val = _fold_block(block, val)
                    i = j
                else:
                    parsed_val = _strip_quotes(val)
                    i += 1
                if key == "name" and not name:
                    name = parsed_val
                elif key == "description" and not description:
                    description = parsed_val

    body = "\n".join(lines[body_start:]).lstrip("\n")
    if not description:
        for ln in body.splitlines():
            s = ln.strip()
            if not s or s.startswith("#") or s.startswith("```"):
                continue
            description = s[:280]
            break
    return {
        "name": (name or fallback_slug).strip(),
        "description": description.strip(),
        "body": body,
    }


def _read_skill_head(skill_dir: Path, slug: str) -> tuple[str, str, bool]:
    md_path = _find_skill_md(skill_dir)
    if md_path is None:
        return slug, "", False
    try:
        with md_path.open("rb") as fh:
            raw = fh.read(_LIST_READ_BYTES)
        meta = parse_frontmatter(raw.decode("utf-8", errors="replace"), fallback_slug=slug)
        return meta["name"] or slug, meta["description"], True
    except OSError:
        return slug, "", False


def _disabled_skill_ids(db) -> set[str]:
    from .store import meta_prefix_rows

    prefix = "skill_disabled:"
    found: set[str] = set()
    for row in meta_prefix_rows(db, prefix, columns="key"):
        key = str(row.get("key") or "")
        if key.startswith(prefix):
            found.add(key[len(prefix):])
    return found


def _scan_root(root: Path, agent_key: str, entries_by_slug: dict[str, dict[str, dict]]) -> None:
    try:
        if not root.is_dir():
            return
        children = list(root.iterdir())
    except OSError:
        return
    for entry in children:
        slug = entry.name
        if not slug or slug.startswith("."):
            continue
        try:
            is_sym = entry.is_symlink()
            broken = is_sym and not entry.exists()
            if not broken and not entry.is_dir():
                continue
            if not broken and _find_skill_md(entry) is None:
                continue
            target = os.readlink(entry) if is_sym else ""
            if broken:
                real = os.path.abspath(os.path.join(str(entry.parent), target)) if target and not os.path.isabs(target) else target
            else:
                real = os.path.realpath(entry)
        except OSError:
            continue
        entries_by_slug.setdefault(slug, {})[agent_key] = {
            "path": str(entry),
            "is_symlink": bool(is_sym),
            "broken": bool(broken),
            "realpath": str(real),
            "target": str(target),
        }


def _build_skill_record(
    *,
    scope: str,
    scope_key: str,
    line_id: str,
    line_name: str,
    slug: str,
    presences: dict[str, dict],
    disabled_ids: set[str],
    scope_roots: dict[str, Path],
) -> dict | None:
    if not presences:
        return None
    canonical_path = ""
    canonical_agent = ""
    for ag in CANONICAL_PRIORITY:
        p = presences.get(ag)
        if p and not p["is_symlink"] and not p["broken"]:
            canonical_path = p["realpath"]
            canonical_agent = ag
            break
    if not canonical_path:
        for ag in CANONICAL_PRIORITY:
            p = presences.get(ag)
            if p and not p["broken"]:
                canonical_path = p["realpath"]
                canonical_agent = ag
                break
    broken_only = False
    if not canonical_path:
        for ag in CANONICAL_PRIORITY:
            p = presences.get(ag)
            if p:
                canonical_path = p["realpath"] or p["path"]
                canonical_agent = ag
                broken_only = True
                break

    if broken_only:
        name, description, has_md = slug, "软链目标目录不存在或已移动", False
    else:
        name, description, has_md = _read_skill_head(Path(canonical_path), slug)
        if not has_md:
            return None

    agents_map: dict[str, dict] = {}
    synced_count = 0
    conflict_count = 0
    present_agents: list[str] = []
    for ag in AGENT_ORDER:
        p = presences.get(ag)
        expected_path = str(scope_roots[ag] / slug) if ag in scope_roots else ""
        if not p:
            agents_map[ag] = {
                "present": False,
                "is_symlink": False,
                "is_canonical": False,
                "same_target": False,
                "broken": False,
                "path": expected_path,
                "target": "",
            }
            continue
        present_agents.append(ag)
        same_target = (not p["broken"]) and bool(canonical_path) and (p["realpath"] == canonical_path)
        is_canonical = same_target and (not p["is_symlink"])
        if same_target and p["is_symlink"]:
            synced_count += 1
        elif not same_target:
            conflict_count += 1
        agents_map[ag] = {
            "present": True,
            "is_symlink": p["is_symlink"],
            "is_canonical": is_canonical,
            "same_target": same_target,
            "broken": p["broken"],
            "path": p["path"],
            "target": p["target"],
        }

    project_presence = presences.get("project")
    if project_presence:
        present_agents.append("project")

    skill_id = f"{scope_key}:{slug}"
    return {
        "id": skill_id,
        "slug": slug,
        "name": name or slug,
        "description": description,
        "scope": scope,
        "scope_key": scope_key,
        "line": line_id,
        "line_name": line_name,
        "enabled": skill_id not in disabled_ids,
        "canonical_path": canonical_path,
        "canonical_agent": canonical_agent,
        "broken": broken_only,
        "agents": agents_map,
        "present_agents": present_agents,
        "project_dir_present": bool(project_presence),
        "project_dir_path": project_presence["path"] if project_presence else "",
        "synced_count": synced_count,
        "conflict_count": conflict_count,
    }


def _collect_all(db, *, home_dir: Path | str | None = None) -> tuple[list[dict], dict[str, Path], list[dict]]:
    home = skills_home(home_dir)
    global_roots, projects = _scope_roots(db, home)
    disabled_ids = _disabled_skill_ids(db)
    items: list[dict] = []

    g_slugs: dict[str, dict[str, dict]] = {}
    for ag in AGENT_ORDER:
        _scan_root(global_roots[ag], ag, g_slugs)
    for slug, presences in g_slugs.items():
        rec = _build_skill_record(
            scope="global",
            scope_key="global",
            line_id="",
            line_name="全局 (User)",
            slug=slug,
            presences=presences,
            disabled_ids=disabled_ids,
            scope_roots=global_roots,
        )
        if rec:
            items.append(rec)

    for proj in projects:
        p_slugs: dict[str, dict[str, dict]] = {}
        for ag, rpath in proj["roots"].items():
            _scan_root(rpath, ag, p_slugs)
        for slug, presences in p_slugs.items():
            rec = _build_skill_record(
                scope="project",
                scope_key=f"line:{proj['line']}",
                line_id=proj["line"],
                line_name=proj["line_name"],
                slug=slug,
                presences=presences,
                disabled_ids=disabled_ids,
                scope_roots=proj["roots"],
            )
            if rec:
                items.append(rec)

    items.sort(key=lambda it: (0 if it["scope"] == "global" else 1, str(it["line_name"]).lower(), it["slug"].lower()))
    return items, global_roots, projects


def list_skills(
    db,
    *,
    scope: str = "",
    agent: str = "",
    query: str = "",
    home_dir: Path | str | None = None,
) -> dict:
    """Discover and summarize skills across global and project-level agent roots."""
    all_items, global_roots, projects = _collect_all(db, home_dir=home_dir)
    scope_f = str(scope or "").strip()
    agent_f = str(agent or "").strip().lower()
    query_f = str(query or "").strip().lower()

    filtered = all_items
    if scope_f and scope_f != "all":
        if scope_f == "global":
            filtered = [it for it in filtered if it["scope"] == "global"]
        else:
            filtered = [it for it in filtered if it["scope_key"] == scope_f or it["line"] == scope_f]
    if agent_f and agent_f != "all":
        filtered = [it for it in filtered if agent_f in it["present_agents"]]
    if query_f:
        filtered = [
            it
            for it in filtered
            if query_f in it["slug"].lower()
            or query_f in it["name"].lower()
            or query_f in it["description"].lower()
            or query_f in it["line_name"].lower()
        ]

    agent_counts = {ag: sum(1 for it in all_items if ag in it["present_agents"]) for ag in (*AGENT_ORDER, "project")}
    summary = {
        "total": len(all_items),
        "filtered": len(filtered),
        "enabled": sum(1 for it in all_items if it["enabled"]),
        "global_count": sum(1 for it in all_items if it["scope"] == "global"),
        "project_count": sum(1 for it in all_items if it["scope"] == "project"),
        "agent_counts": agent_counts,
    }
    return {
        "items": filtered,
        "recent": get_recent_skills(db),
        "summary": summary,
        "migration": inspect_skill_migration(db, home_dir=home_dir, base_items=all_items),
        "roots": {k: {"path": str(v), "exists": v.is_dir()} for k, v in global_roots.items()},
        "projects": [
            {
                "line": p["line"],
                "line_name": p["line_name"],
                "root_path": p["root_path"],
                "roots": {k: str(v) for k, v in p["roots"].items()},
            }
            for p in projects
        ],
    }


def _find_skill(db, skill_id: str, *, home_dir: Path | str | None = None) -> tuple[dict, dict[str, Path], list[dict]]:
    clean_id = str(skill_id or "").strip()
    if not clean_id:
        raise Problem("缺少 Skill 标识")
    items, global_roots, projects = _collect_all(db, home_dir=home_dir)
    for it in items:
        if it["id"] == clean_id:
            return it, global_roots, projects
    raise Problem("未找到对应 Skill", 404)


def _roots_for_scope(scope_key: str, global_roots: dict[str, Path], projects: list[dict]) -> dict[str, Path]:
    if scope_key == "global":
        return global_roots
    if scope_key.startswith("line:"):
        lid = scope_key[len("line:"):]
        for proj in projects:
            if proj["line"] == lid:
                return proj["roots"]
    raise Problem("所选作用域不存在或未绑定有效的本地项目目录")


def get_skill_detail(db, skill_id: str, *, home_dir: Path | str | None = None) -> dict:
    """Return full SKILL.md contents, parsed frontmatter/body, and sibling file list."""
    item, _, _ = _find_skill(db, skill_id, home_dir=home_dir)
    cpath = Path(item["canonical_path"])
    content = ""
    body = ""
    files: list[str] = []
    if not item["broken"] and cpath.is_dir():
        md_path = _find_skill_md(cpath)
        if md_path is not None:
            content = md_path.read_text(encoding="utf-8", errors="replace")
            parsed = parse_frontmatter(content, fallback_slug=item["slug"])
            body = parsed["body"]
        try:
            for root_dir, dirnames, filenames in os.walk(cpath):
                dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
                for fn in sorted(filenames):
                    if fn.startswith("."):
                        continue
                    rel = os.path.relpath(os.path.join(root_dir, fn), cpath)
                    files.append(rel)
                    if len(files) >= 50:
                        break
                if len(files) >= 50:
                    break
        except OSError:
            pass
    return {
        **item,
        "content": content,
        "body": body,
        "files": files,
    }


def _yaml_scalar(value: str) -> str:
    s = str(value or "").replace("\r\n", "\n").strip()
    if "\n" in s:
        indented = "\n".join("  " + ln if ln else "" for ln in s.splitlines())
        return ">\n" + indented
    if not s:
        return '""'
    if re.search(r'[:#\[\]{}&*!|>\'"%@`]|^\s|\s$', s):
        escaped = s.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return s


def _render_skill_md(name: str, description: str, body: str) -> str:
    clean_name = _yaml_scalar(name)
    clean_desc = _yaml_scalar(description)
    clean_body = str(body or "").replace("\r\n", "\n").strip()
    header = f"---\nname: {clean_name}\ndescription: {clean_desc}\n---\n"
    if not clean_body:
        return header + f"\n# {name}\n"
    return header + "\n" + clean_body + "\n"


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".skill_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _validate_targets(raw_targets, *, default_all: bool = False) -> list[str]:
    if raw_targets is None:
        return list(AGENT_ORDER) if default_all else []
    if not isinstance(raw_targets, (list, tuple)):
        raise Problem("目标 Agent 参数格式无效")
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in raw_targets:
        key = str(item or "").strip().lower()
        if key not in AGENT_ORDER:
            raise Problem(f"不支持的目标 Agent：{key}")
        if key not in seen:
            seen.add(key)
            cleaned.append(key)
    return cleaned


def _exists_any(path: Path) -> bool:
    return path.is_symlink() or path.exists()


def create_skill(db, data: dict, *, home_dir: Path | str | None = None) -> dict:
    """Create canonical SKILL.md and symlink it to selected agent skill roots."""
    slug = str(data.get("slug") or "").strip().lower()
    if not _SLUG_RE.fullmatch(slug):
        raise Problem("Skill 标识仅支持小写字母、数字、- 和 _，且需以字母或数字开头（最长 64 字符）")
    name = str(data.get("name") or "").strip()[:80] or slug
    description = field(data, "description", 600)
    raw_body = str(data.get("body") or "")
    if len(raw_body.encode("utf-8")) > _MAX_BODY_BYTES:
        raise Problem("Skill 正文内容过长（上限 64 KB）")

    targets = _validate_targets(data.get("targets"), default_all=True)
    if not targets:
        raise Problem("请至少选择一个目标 Agent")

    home = skills_home(home_dir)
    global_roots, projects = _scope_roots(db, home)
    raw_scope = str(data.get("scope") or "global").strip()
    raw_line = str(data.get("line") or "").strip()
    if raw_scope == "global":
        scope_key = "global"
    elif raw_scope == "project":
        if not raw_line:
            raise Problem("请选择关联的本地项目")
        scope_key = f"line:{raw_line}"
    elif raw_scope.startswith("line:"):
        scope_key = raw_scope
    else:
        raise Problem("无效的作用域参数")

    scope_roots = _roots_for_scope(scope_key, global_roots, projects)
    primary = "agents" if "agents" in targets else next(ag for ag in AGENT_ORDER if ag in targets)
    canonical_dir = scope_roots[primary] / slug

    for ag in targets:
        if _exists_any(scope_roots[ag] / slug):
            raise Problem(f"目标路径已存在同名 Skill：{slug}（{AGENT_LABELS[ag]['short']}）", 409)

    md_text = _render_skill_md(name, description, raw_body)
    canonical_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(canonical_dir / "SKILL.md", md_text)

    for ag in targets:
        if ag == primary:
            continue
        link_path = scope_roots[ag] / slug
        link_path.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(str(canonical_dir), str(link_path))

    return get_skill_detail(db, f"{scope_key}:{slug}", home_dir=home)


def _assert_known_skill_dir(cpath: Path, global_roots: dict[str, Path], projects: list[dict]) -> Path:
    resolved = cpath.resolve()
    allowed_parents = [r.resolve() for r in global_roots.values()]
    for proj in projects:
        for r in proj["roots"].values():
            allowed_parents.append(r.resolve())
    for parent in allowed_parents:
        try:
            if resolved.parent == parent:
                return resolved
        except OSError:
            continue
    raise Problem("拒绝操作未知目录外的 Skill 路径", 400)


def update_skill(db, data: dict, *, home_dir: Path | str | None = None) -> dict:
    """Atomically update canonical SKILL.md (raw content or structured fields)."""
    item, global_roots, projects = _find_skill(db, str(data.get("id") or ""), home_dir=home_dir)
    if item["broken"]:
        raise Problem("该 Skill 软链目标不存在，无法编辑")
    cpath = Path(item["canonical_path"])
    if not cpath.is_dir():
        raise Problem("未找到 Skill 主目录", 404)
    # Allow editing canonical target even when symlink points to shared store, as long as symlink was inside known root
    md_path = _find_skill_md(cpath) or (cpath / "SKILL.md")
    if data.get("content") is not None:
        text = str(data.get("content") or "")
        if not text.strip():
            raise Problem("SKILL.md 内容不能为空")
        if len(text.encode("utf-8")) > _MAX_BODY_BYTES * 2:
            raise Problem("SKILL.md 内容过大")
    else:
        name = str(data.get("name") or item["name"] or item["slug"]).strip()[:80]
        description = field({"description": data.get("description") if data.get("description") is not None else item["description"]}, "description", 600)
        body = str(data.get("body") or "")
        if len(body.encode("utf-8")) > _MAX_BODY_BYTES:
            raise Problem("Skill 正文内容过长（上限 64 KB）")
        text = _render_skill_md(name, description, body)
    try:
        _atomic_write_text(md_path, text)
    except OSError as exc:
        raise Problem(f"写入 SKILL.md 失败：{exc}")
    return get_skill_detail(db, item["id"], home_dir=home_dir)


def toggle_skill(db, data: dict, *, home_dir: Path | str | None = None) -> dict:
    """Persist enable/disable state in SQLite meta without touching disk files."""
    item, _, _ = _find_skill(db, str(data.get("id") or ""), home_dir=home_dir)
    enabled = bool(data.get("enabled"))
    key = "skill_disabled:" + item["id"]
    if enabled:
        db.execute("DELETE FROM meta WHERE key=?", (key,))
    else:
        db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, '1')", (key,))
    return {"id": item["id"], "enabled": enabled}


def _sync_item_to_targets(item: dict, scope_roots: dict[str, Path], targets: list[str]) -> dict:
    canonical_real = os.path.realpath(item["canonical_path"])
    created: list[str] = []
    already_synced: list[str] = []
    conflicts: list[dict] = []
    for ag in targets:
        target_path = scope_roots[ag] / item["slug"]
        if target_path.is_symlink():
            if not target_path.exists():
                target_path.unlink()
                target_path.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(canonical_real, str(target_path))
                created.append(ag)
            elif os.path.realpath(target_path) == canonical_real:
                already_synced.append(ag)
            else:
                conflicts.append({"id": item["id"], "slug": item["slug"], "agent": ag, "path": str(target_path), "reason": "存在指向其他路径的软链"})
        elif target_path.exists():
            if os.path.realpath(target_path) == canonical_real:
                already_synced.append(ag)
            else:
                conflicts.append({"id": item["id"], "slug": item["slug"], "agent": ag, "path": str(target_path), "reason": "存在独立实目录，已跳过防覆盖"})
        else:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(canonical_real, str(target_path))
            created.append(ag)
    return {"created": created, "already_synced": already_synced, "conflicts": conflicts}


def sync_skill(db, data: dict, *, home_dir: Path | str | None = None) -> dict:
    """Create or remove symlinks for a single skill across selected agents."""
    item, global_roots, projects = _find_skill(db, str(data.get("id") or ""), home_dir=home_dir)
    action = str(data.get("action") or "sync").strip().lower()
    targets = _validate_targets(data.get("targets"), default_all=False)
    if not targets:
        raise Problem("请选择至少一个目标 Agent")
    scope_roots = _roots_for_scope(item["scope_key"], global_roots, projects)

    if action == "unsync":
        removed: list[str] = []
        for ag in targets:
            target_path = scope_roots[ag] / item["slug"]
            if not _exists_any(target_path):
                continue
            if not target_path.is_symlink():
                raise Problem(f"「{AGENT_LABELS[ag]['short']}」是真实主目录而非软链，已阻止断开以防数据丢失", 400)
            target_path.unlink()
            removed.append(ag)
        return {"action": "unsync", "removed": removed, "detail": get_skill_detail(db, item["id"], home_dir=home_dir)}

    if action != "sync":
        raise Problem("不支持的同步操作类型")
    if item["broken"]:
        raise Problem("源软链已损坏，无法继续同步到其他 Agent")
    res = _sync_item_to_targets(item, scope_roots, targets)
    return {"action": "sync", **res, "detail": get_skill_detail(db, item["id"], home_dir=home_dir)}


def sync_all_skills(db, data: dict, *, home_dir: Path | str | None = None) -> dict:
    """Batch symlink sync for all skills in a scope without overwriting existing real dirs."""
    all_items, global_roots, projects = _collect_all(db, home_dir=home_dir)
    scope_key = str(data.get("scope") or "global").strip()
    if scope_key != "global" and not scope_key.startswith("line:"):
        scope_key = "global" if scope_key == "all" else f"line:{scope_key}"
    scope_roots = _roots_for_scope(scope_key, global_roots, projects)
    targets = _validate_targets(data.get("targets"), default_all=True)
    if not targets:
        raise Problem("请选择至少一个目标 Agent")
    only_enabled = data.get("only_enabled", True) is not False

    created = 0
    already_synced = 0
    conflicts: list[dict] = []
    matched = [
        it
        for it in all_items
        if it["scope_key"] == scope_key and not it["broken"] and (not only_enabled or it["enabled"])
    ]
    for it in matched:
        res = _sync_item_to_targets(it, scope_roots, targets)
        created += len(res["created"])
        already_synced += len(res["already_synced"])
        conflicts.extend(res["conflicts"])
    return {
        "scope": scope_key,
        "targets": targets,
        "total": len(matched),
        "created": created,
        "already_synced": already_synced,
        "conflicts": conflicts[:40],
        "conflict_count": len(conflicts),
    }


def delete_skill(db, data: dict, *, home_dir: Path | str | None = None) -> dict:
    """Delete a skill's symlinks and canonical directory (restricted to known skill roots)."""
    item, global_roots, projects = _find_skill(db, str(data.get("id") or ""), home_dir=home_dir)
    scope_roots = _roots_for_scope(item["scope_key"], global_roots, projects)
    cpath = Path(item["canonical_path"])

    if not item["broken"]:
        resolved_canonical = _assert_known_skill_dir(cpath, global_roots, projects)
    else:
        resolved_canonical = None

    removed_links: list[str] = []
    for ag, root_dir in scope_roots.items():
        cand = root_dir / item["slug"]
        if cand.is_symlink():
            if item["broken"] or (resolved_canonical and os.path.realpath(cand) == str(resolved_canonical)):
                cand.unlink()
                removed_links.append(ag)

    if resolved_canonical and resolved_canonical.is_dir():
        shutil.rmtree(resolved_canonical)
    db.execute("DELETE FROM meta WHERE key=?", ("skill_disabled:" + item["id"],))
    _prune_recent_skill(db, skill_id=item["id"], slug=item["slug"])
    return {"id": item["id"], "deleted": True, "removed_links": removed_links}


def _normalize_recent_entry(raw) -> dict | None:
    if isinstance(raw, str):
        slug = raw.strip().lower()
        sid = ""
        used_at = 0
    elif isinstance(raw, dict):
        slug = str(raw.get("slug") or "").strip().lower()
        sid = str(raw.get("id") or "").strip()
        if not slug and ":" in sid:
            slug = sid.rsplit(":", 1)[-1].strip().lower()
        try:
            used_at = int(raw.get("used_at") or 0)
        except (TypeError, ValueError):
            used_at = 0
    else:
        return None
    if not slug or slug in BUILTIN_SLASH_COMMANDS or not _SLUG_RE.fullmatch(slug):
        return None
    return {"id": sid, "slug": slug, "used_at": used_at}


def get_recent_skills(db) -> list[dict]:
    """Return MRU list of manually selected skills persisted in meta."""
    row = db.execute("SELECT value FROM meta WHERE key=?", (RECENT_SKILLS_KEY,)).fetchone()
    if not row or not row["value"]:
        return []
    try:
        parsed = json.loads(row["value"])
    except (ValueError, TypeError):
        return []
    if not isinstance(parsed, list):
        return []
    seen: set[str] = set()
    cleaned: list[dict] = []
    for item in parsed:
        norm = _normalize_recent_entry(item)
        if not norm or norm["slug"] in seen:
            continue
        seen.add(norm["slug"])
        cleaned.append(norm)
        if len(cleaned) >= MAX_RECENT_SKILLS:
            break
    return cleaned


def _save_recent_skills(db, entries: list[dict]) -> None:
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (RECENT_SKILLS_KEY, json.dumps(entries[:MAX_RECENT_SKILLS], ensure_ascii=False)),
    )


def _prune_recent_skill(db, *, skill_id: str, slug: str) -> None:
    cur = get_recent_skills(db)
    if not cur:
        return
    clean_id = str(skill_id or "").strip()
    clean_slug = str(slug or "").strip().lower()
    kept = [
        it
        for it in cur
        if not (it.get("id") == clean_id or (not it.get("id") and it.get("slug") == clean_slug))
    ]
    if len(kept) != len(cur):
        _save_recent_skills(db, kept)


def record_recent_skills(db, data: dict) -> list[dict]:
    """Record one or more manually chosen skills in MRU order."""
    if not isinstance(data, dict):
        raise Problem("参数格式无效", 400)
    raw_items: list = []
    if isinstance(data.get("items"), list):
        raw_items.extend(data["items"])
    if isinstance(data.get("slugs"), list):
        raw_items.extend({"slug": s} for s in data["slugs"])
    if data.get("slug") or data.get("id"):
        raw_items.append({"id": data.get("id") or "", "slug": data.get("slug") or ""})

    stamp = int(time.time())
    incoming: list[dict] = []
    for item in raw_items:
        norm = _normalize_recent_entry(item)
        if norm:
            if not norm["used_at"]:
                norm["used_at"] = stamp
            incoming.append(norm)
    if not incoming:
        return get_recent_skills(db)

    merged: list[dict] = []
    seen: set[str] = set()
    for item in [*incoming, *get_recent_skills(db)]:
        if item["slug"] in seen:
            continue
        seen.add(item["slug"])
        merged.append(item)
        if len(merged) >= MAX_RECENT_SKILLS:
            break
    _save_recent_skills(db, merged)
    return merged


def extract_slash_skill_slugs(text: str) -> list[str]:
    """Extract distinct explicit /skill-slug tokens from user text, ignoring URLs, paths, and built-in modes."""
    raw = str(text or "")
    if "/" not in raw:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for m in _SLASH_SKILL_RE.finditer(raw):
        slug = m.group(1).strip().lower()
        if not slug or slug in BUILTIN_SLASH_COMMANDS or slug in seen:
            continue
        if not _SLUG_RE.fullmatch(slug):
            continue
        seen.add(slug)
        found.append(slug)
    return found


def _scan_single_slug(roots: dict[str, Path], slug: str) -> dict[str, dict]:
    presences: dict[str, dict] = {}
    for ag, root in roots.items():
        entry = root / slug
        try:
            is_sym = entry.is_symlink()
            broken = is_sym and not entry.exists()
            if not broken and not entry.is_dir():
                continue
            if not broken and _find_skill_md(entry) is None:
                continue
            target = os.readlink(entry) if is_sym else ""
            if broken:
                real = os.path.abspath(os.path.join(str(entry.parent), target)) if target and not os.path.isabs(target) else target
            else:
                real = os.path.realpath(entry)
        except OSError:
            continue
        presences[ag] = {
            "path": str(entry),
            "is_symlink": bool(is_sym),
            "broken": bool(broken),
            "realpath": str(real),
            "target": str(target),
        }
    return presences


def _lookup_ecosystem_skill_by_slug(home: Path, slug: str) -> dict | None:
    clean_slug = str(slug or "").strip()
    if not clean_slug:
        return None
    candidate_dirs: list[Path] = [home / ".codex" / "skills" / ".system"]
    plugins_dir = home / ".gemini" / "config" / "plugins"
    try:
        if plugins_dir.is_dir():
            for plug in sorted(plugins_dir.iterdir(), key=lambda p: p.name.lower()):
                if plug.name and not plug.name.startswith("."):
                    candidate_dirs.append(plug / "skills")
    except OSError:
        pass
    for _, rel_dir in (
        ("codex", ".codex/skills"),
        ("claude", ".claude/skills"),
        ("antigravity", ".gemini/config/skills"),
        ("agents", ".agents/skills"),
        *_ECOSYSTEM_SKILL_ROOTS,
    ):
        candidate_dirs.append(home / rel_dir)

    for root_dir in candidate_dirs:
        if not root_dir.is_dir():
            continue
        direct = root_dir / clean_slug
        entry: Path | None = None
        if direct.is_dir() and _find_skill_md(direct) is not None:
            entry = direct
        else:
            for found_slug, found_dir in _iter_skill_dirs(root_dir, max_depth=2):
                if found_slug == clean_slug:
                    entry = found_dir
                    break
        if entry is None:
            continue
        md_path = _find_skill_md(entry)
        s_name, s_desc, _ = _read_skill_head(entry, clean_slug)
        excerpt = ""
        if md_path is not None:
            try:
                parsed = parse_frontmatter(md_path.read_text(encoding="utf-8", errors="replace"), fallback_slug=clean_slug)
                excerpt = parsed["body"].strip()[:2400]
            except OSError:
                excerpt = ""
        try:
            cpath = str(entry.resolve())
        except OSError:
            cpath = str(entry)
        return {
            "id": f"ecosystem:{clean_slug}",
            "slug": clean_slug,
            "name": str(s_name or clean_slug),
            "description": str(s_desc or "")[:280],
            "scope": "ecosystem",
            "path": cpath,
            "skill_md_path": str(md_path) if md_path is not None else str(Path(cpath) / "SKILL.md"),
            "excerpt": excerpt,
        }
    return None


def _lookup_skill_by_slug(
    line_id: str,
    slug: str,
    disabled_ids: set[str],
    global_roots: dict[str, Path],
    proj: dict | None,
    *,
    home_dir: Path | str | None = None,
) -> dict | None:
    candidates: list[tuple[str, str, str, dict[str, Path]]] = []
    if proj:
        candidates.append(("project", f"line:{line_id}", proj["line_name"], proj["roots"]))
    candidates.append(("global", "global", "全局 (User)", global_roots))

    for scope, scope_key, line_name, roots in candidates:
        presences = _scan_single_slug(roots, slug)
        if not presences:
            continue
        rec = _build_skill_record(
            scope=scope,
            scope_key=scope_key,
            line_id=line_id if scope == "project" else "",
            line_name=line_name,
            slug=slug,
            presences=presences,
            disabled_ids=disabled_ids,
            scope_roots=roots,
        )
        if not rec or not rec["enabled"] or rec["broken"]:
            continue
        cpath = Path(rec["canonical_path"])
        md_path = _find_skill_md(cpath)
        excerpt = ""
        if md_path is not None:
            try:
                parsed = parse_frontmatter(md_path.read_text(encoding="utf-8", errors="replace"), fallback_slug=slug)
                excerpt = parsed["body"].strip()[:2400]
            except OSError:
                excerpt = ""
        return {
            "id": rec["id"],
            "slug": rec["slug"],
            "name": rec["name"],
            "description": rec["description"][:280],
            "scope": rec["scope"],
            "path": rec["canonical_path"],
            "skill_md_path": str(md_path) if md_path is not None else str(cpath / "SKILL.md"),
            "excerpt": excerpt,
        }
    if f"global:{slug}" in disabled_ids or (line_id and f"line:{line_id}:{slug}" in disabled_ids):
        return None
    return _lookup_ecosystem_skill_by_slug(skills_home(home_dir), slug)


def prompt_skill_context(
    db,
    line_id: str,
    *,
    prompt_text: str = "",
    extra_slugs: list[str] | tuple[str, ...] | None = None,
    stage_skill_mode: str = "auto",
    stage_label: str = "",
    home_dir: Path | str | None = None,
) -> dict:
    """Compact project-level enabled skills, disabled slugs, explicitly /selected skills, and workflow-stage pinned skills."""
    clean_line = str(line_id or "").strip()
    mode = str(stage_skill_mode or "auto").strip().lower()
    if mode not in ("auto", "pin", "off"):
        mode = "auto"
    selected_slugs = extract_slash_skill_slugs(prompt_text)
    pinned_slugs: list[str] = []
    if mode == "pin" and isinstance(extra_slugs, (list, tuple)):
        seen_sel = set(selected_slugs)
        for raw_s in extra_slugs[:8]:
            s_val = str(raw_s or "").strip()
            if s_val and s_val not in seen_sel and s_val not in pinned_slugs:
                pinned_slugs.append(s_val)
    if not clean_line and not selected_slugs and not pinned_slugs and mode != "off":
        return {}
    home = skills_home(home_dir)
    global_roots, projects = _scope_roots(db, home)
    disabled_ids = _disabled_skill_ids(db)
    proj = next((p for p in projects if p["line"] == clean_line), None) if clean_line else None

    project_skills: list[dict] = []
    disabled_slugs: list[str] = []
    for key in sorted(disabled_ids):
        if clean_line and key.startswith(f"line:{clean_line}:"):
            disabled_slugs.append(key[len(f"line:{clean_line}:"):])
        elif key.startswith("global:"):
            disabled_slugs.append(key[len("global:"):])

    if proj and mode != "off":
        p_slugs: dict[str, dict[str, dict]] = {}
        for ag, rpath in proj["roots"].items():
            _scan_root(rpath, ag, p_slugs)
        for slug in sorted(p_slugs):
            rec = _build_skill_record(
                scope="project",
                scope_key=f"line:{clean_line}",
                line_id=clean_line,
                line_name=proj["line_name"],
                slug=slug,
                presences=p_slugs[slug],
                disabled_ids=disabled_ids,
                scope_roots=proj["roots"],
            )
            if rec and rec["enabled"] and not rec["broken"]:
                project_skills.append(
                    {
                        "slug": rec["slug"],
                        "name": rec["name"],
                        "description": rec["description"][:180],
                        "path": rec["canonical_path"],
                    }
                )
                if len(project_skills) >= 12:
                    break

    selected_skills: list[dict] = []
    for slug in selected_slugs:
        found = _lookup_skill_by_slug(clean_line, slug, disabled_ids, global_roots, proj, home_dir=home)
        if found:
            selected_skills.append(found)
            if len(selected_skills) >= 6:
                break

    stage_skills: list[dict] = []
    for slug in pinned_slugs:
        found = _lookup_skill_by_slug(clean_line, slug, disabled_ids, global_roots, proj, home_dir=home)
        if found:
            stage_skills.append(found)
            if len(stage_skills) >= 8:
                break

    out: dict = {}
    if project_skills:
        out["project_skills"] = project_skills
        # Progressive skill disclosure catalog: slug + short description only; full SKILL.md read on demand via veeco_read_skill.
        out["skill_catalog"] = [
            {"slug": s["slug"], "description": s["description"][:120]}
            for s in project_skills[:12]
        ]
    if disabled_slugs:
        out["disabled_skills"] = disabled_slugs[:12]
    if selected_skills:
        out["selected_skills"] = selected_skills
    if mode == "off":
        out["stage_skill_mode"] = "off"
        if stage_label:
            out["stage_skill_label"] = str(stage_label).strip()[:32]
    elif stage_skills:
        out["stage_skills"] = stage_skills
        out["stage_skill_mode"] = "pin"
        if stage_label:
            out["stage_skill_label"] = str(stage_label).strip()[:32]
    return out


_ECOSYSTEM_SKILL_ROOTS: tuple[tuple[str, str], ...] = (
    ("hermes", ".hermes/skills"),
    ("pi", ".pi/agent/skills"),
    ("openclaw", ".openclaw/skills"),
    ("openclaw", ".openclaw/workspace/skills"),
    ("cursor", ".cursor/skills-cursor"),
    ("cursor", ".cursor/skills"),
    ("opencode", ".opencode/skills"),
    ("goose", ".config/goose/skills"),
)

_SKIP_SKILL_DIRS = frozenset({".venv", "venv", "node_modules", "__pycache__", ".git", "dist", "build"})
_SOURCE_DISPLAY_ORDER = (
    "codex",
    "claude",
    "antigravity",
    "cursor",
    "hermes",
    "openclaw",
    "opencode",
    "pi",
    "goose",
    "agents",
    "project",
)


def _sort_sources(sources: list[str]) -> list[str]:
    rank = {key: i for i, key in enumerate(_SOURCE_DISPLAY_ORDER)}
    unique = {str(s).strip() for s in sources if str(s).strip()}
    return sorted(unique, key=lambda s: (rank.get(s, 999), s))


def _iter_skill_dirs(root_dir: Path, *, max_depth: int = 2) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    visited_real: set[str] = set()
    try:
        if not root_dir.is_dir():
            return found
        top_entries = sorted(root_dir.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return found

    for entry in top_entries:
        name = entry.name
        if not name or name.startswith(".") or name in _SKIP_SKILL_DIRS:
            continue
        try:
            if not entry.is_dir():
                continue
            real = os.path.realpath(entry)
        except OSError:
            continue
        if real in visited_real:
            continue
        if _find_skill_md(entry) is not None:
            visited_real.add(real)
            found.append((name, entry))
            continue
        if max_depth < 2:
            continue
        try:
            sub_entries = sorted(entry.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for child in sub_entries:
            cname = child.name
            if not cname or cname.startswith(".") or cname in _SKIP_SKILL_DIRS:
                continue
            try:
                if not child.is_dir() or _find_skill_md(child) is None:
                    continue
                creal = os.path.realpath(child)
            except OSError:
                continue
            if creal in visited_real:
                continue
            visited_real.add(creal)
            found.append((cname, child))
    return found


def discover_ecosystem_skills(db, *, home_dir: Path | str | None = None) -> dict:
    """Read-only scan across Veeco built-in roots, Codex .system, Antigravity plugins, and extended CLI ecosystems."""
    home = skills_home(home_dir)
    base = list_skills(db, home_dir=home) if db is not None else {"items": []}
    by_slug: dict[str, dict] = {}

    def _merge_skill(slug: str, src_key: str, entry_dir: Path | None = None, *, name: str = "", description: str = "", enabled: bool = True) -> None:
        clean_slug = str(slug or "").strip()
        if not clean_slug:
            return
        existing = by_slug.get(clean_slug)
        if existing is not None:
            if src_key and src_key not in existing["sources"]:
                existing["sources"].append(src_key)
            return
        s_name = name
        s_desc = description
        if entry_dir is not None and not s_name:
            s_name, s_desc, _ = _read_skill_head(entry_dir, clean_slug)
        by_slug[clean_slug] = {
            "id": clean_slug,
            "slug": clean_slug,
            "name": str(s_name or clean_slug)[:48],
            "description": str(s_desc or "")[:120],
            "sources": [src_key] if src_key else [],
            "enabled": bool(enabled),
        }

    for it in base.get("items") or []:
        slug = str(it.get("slug") or it.get("id") or "").strip()
        if not slug:
            continue
        sources = _sort_sources(list(it.get("present_agents") or []))
        by_slug[slug] = {
            "id": slug,
            "slug": slug,
            "name": str(it.get("name") or slug)[:48],
            "description": str(it.get("description") or "")[:120],
            "sources": sources,
            "enabled": bool(it.get("enabled", True)),
        }

    # Include Codex system built-in skills under ~/.codex/skills/.system/*
    for slug, entry in _iter_skill_dirs(home / ".codex" / "skills" / ".system", max_depth=1):
        _merge_skill(slug, "codex", entry)

    # Include Antigravity plugin skills under ~/.gemini/config/plugins/*/skills/*
    plugins_dir = home / ".gemini" / "config" / "plugins"
    try:
        if plugins_dir.is_dir():
            for plug in sorted(plugins_dir.iterdir(), key=lambda p: p.name.lower()):
                if not plug.name or plug.name.startswith("."):
                    continue
                for slug, entry in _iter_skill_dirs(plug / "skills", max_depth=1):
                    _merge_skill(slug, "antigravity", entry)
    except OSError:
        pass

    # Include top-level and depth-2 category folders across built-in & extended ecosystem roots
    for src_key, rel_dir in (
        ("codex", ".codex/skills"),
        ("claude", ".claude/skills"),
        ("antigravity", ".gemini/config/skills"),
        ("agents", ".agents/skills"),
        *_ECOSYSTEM_SKILL_ROOTS,
    ):
        for slug, entry in _iter_skill_dirs(home / rel_dir, max_depth=2):
            _merge_skill(slug, src_key, entry)

    root_counts: dict[str, int] = {}
    for rec in by_slug.values():
        rec["sources"] = _sort_sources(rec["sources"])
        for src in rec["sources"]:
            root_counts[src] = root_counts.get(src, 0) + 1

    items = sorted(by_slug.values(), key=lambda x: (x["name"].lower(), x["slug"].lower()))
    return {
        "total": len(items),
        "items": items,
        "roots": root_counts,
    }


_MIGRATION_SOURCE_LABELS: dict[str, str] = {
    "cursor": "Cursor",
    "hermes": "Hermes",
    "openclaw": "OpenClaw",
    "pi": "Pi",
    "opencode": "OpenCode",
    "goose": "Goose",
    "codex": "Codex",
    "claude": "Claude",
    "antigravity": "Antigravity",
    "agents": "通用 (.agents)",
}


def _resolve_active_sync_targets(db, home: Path, requested_targets=None) -> list[str]:
    if requested_targets:
        valid = _validate_targets(requested_targets, default_all=False)
        return valid if valid else ["agents"]
    targets = ["agents"]
    installed_clis: set[str] = set()
    if db is not None:
        try:
            from . import providers

            prov = providers.list_providers(db, None)
            for cid in (prov.get("detected_cli_agents") or []):
                installed_clis.add(str(cid).strip().lower())
            for cid in (prov.get("enabled_cli_agents") or []):
                installed_clis.add(str(cid).strip().lower())
        except Exception:
            pass
    root_markers = {
        "codex": home / ".codex",
        "claude": home / ".claude",
        "antigravity": home / ".gemini" / "config",
    }
    for ag in ("codex", "claude", "antigravity"):
        if ag in installed_clis or root_markers[ag].is_dir():
            targets.append(ag)
    return targets


def _scan_external_ecosystem_entries(home: Path) -> dict[str, dict]:
    """Return external ecosystem skill dirs keyed by clean slug (excluding hidden/internal .system dirs)."""
    found: dict[str, dict] = {}

    def _record(raw_slug: str, src_key: str, entry_dir: Path) -> None:
        clean = re.sub(r"[^a-z0-9_-]+", "-", str(raw_slug or "").strip().lower()).strip("-")
        if not clean or not _SLUG_RE.match(clean):
            return
        try:
            if not entry_dir.is_dir() or _find_skill_md(entry_dir) is None:
                return
            real_dir = Path(os.path.realpath(entry_dir))
            if not real_dir.is_dir() or _find_skill_md(real_dir) is None:
                return
        except OSError:
            return
        rec = found.get(clean)
        if rec is None:
            s_name, s_desc, _ = _read_skill_head(real_dir, clean)
            found[clean] = {
                "slug": clean,
                "name": str(s_name or clean)[:48],
                "description": str(s_desc or "")[:120],
                "sources": [src_key],
                "canonical_path": str(real_dir),
            }
        elif src_key not in rec["sources"]:
            rec["sources"].append(src_key)

    for src_key, rel_dir in _ECOSYSTEM_SKILL_ROOTS:
        for slug, entry in _iter_skill_dirs(home / rel_dir, max_depth=2):
            _record(slug, src_key, entry)

    plugins_dir = home / ".gemini" / "config" / "plugins"
    try:
        if plugins_dir.is_dir():
            for plug in sorted(plugins_dir.iterdir(), key=lambda p: p.name.lower()):
                if not plug.name or plug.name.startswith("."):
                    continue
                for slug, entry in _iter_skill_dirs(plug / "skills", max_depth=1):
                    _record(slug, "antigravity", entry)
    except OSError:
        pass
    return found


def inspect_skill_migration(db, *, home_dir: Path | str | None = None, base_items: list[dict] | None = None) -> dict:
    """Read-only summary of external ecosystem skills and unsynced per-CLI skills available for 1-click symlink migration."""
    home = skills_home(home_dir)
    if base_items is None:
        all_items, _, _ = _collect_all(db, home_dir=home)
    else:
        all_items = base_items

    global_items = {it["slug"]: it for it in all_items if it.get("scope") == "global" and not it.get("broken")}
    target_clis = _resolve_active_sync_targets(db, home)
    ext_map = _scan_external_ecosystem_entries(home)

    source_totals: dict[str, int] = {}
    source_migratable: dict[str, int] = {}
    migratable_items: list[dict] = []

    for it in global_items.values():
        present = list(it.get("present_agents") or [])
        for ag in present:
            if ag != "agents":
                source_totals[ag] = source_totals.get(ag, 0) + 1
        missing_targets = [t for t in target_clis if t not in present]
        if missing_targets and it.get("enabled", True):
            non_agent_srcs = [ag for ag in present if ag != "agents"] or ["agents"]
            for ag in non_agent_srcs:
                source_migratable[ag] = source_migratable.get(ag, 0) + 1
            migratable_items.append({
                "slug": it["slug"],
                "name": it["name"],
                "kind": "unsynced",
                "sources": _sort_sources(non_agent_srcs),
                "missing_targets": missing_targets,
            })

    external_only_count = 0
    for slug, ext in sorted(ext_map.items()):
        ext_srcs = _sort_sources(ext["sources"])
        for s in ext_srcs:
            source_totals[s] = source_totals.get(s, 0) + 1
        if slug not in global_items:
            external_only_count += 1
            for s in ext_srcs:
                source_migratable[s] = source_migratable.get(s, 0) + 1
            migratable_items.append({
                "slug": slug,
                "name": ext["name"],
                "kind": "external",
                "sources": ext_srcs,
                "missing_targets": target_clis,
            })

    unsynced_count = sum(1 for x in migratable_items if x["kind"] == "unsynced")
    sources_summary = [
        {
            "source": src,
            "label": _MIGRATION_SOURCE_LABELS.get(src, src.capitalize()),
            "total": source_totals.get(src, 0),
            "migratable": source_migratable.get(src, 0),
        }
        for src in _sort_sources(list(source_totals.keys()))
        if src != "agents" and source_totals.get(src, 0) > 0
    ]
    return {
        "targets": target_clis,
        "external_only_count": external_only_count,
        "unsynced_count": unsynced_count,
        "migratable_count": external_only_count + unsynced_count,
        "global_total": len(global_items),
        "sources": sources_summary,
        "items": migratable_items[:80],
    }


def migrate_ecosystem_skills(db, data: dict | None = None, *, home_dir: Path | str | None = None) -> dict:
    """Non-destructively symlink external ecosystem skills into ~/.agents/skills and share across target CLIs."""
    payload = data if isinstance(data, dict) else {}
    home = skills_home(home_dir)
    global_roots = _global_roots(home)
    targets = _resolve_active_sync_targets(db, home, payload.get("targets"))
    raw_sources = payload.get("sources")
    source_filter = {str(s).strip().lower() for s in raw_sources if str(s).strip()} if isinstance(raw_sources, list) and raw_sources else set()

    ext_map = _scan_external_ecosystem_entries(home)
    agents_root = global_roots["agents"]
    imported_slugs: list[str] = []
    conflicts: list[dict] = []

    for slug, ext in sorted(ext_map.items()):
        if source_filter and not (source_filter & set(ext["sources"])):
            continue
        dest = agents_root / slug
        src_real = ext["canonical_path"]
        if dest.is_symlink():
            if not dest.exists():
                dest.unlink()
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(src_real, str(dest))
                imported_slugs.append(slug)
            elif os.path.realpath(dest) != src_real:
                conflicts.append({"slug": slug, "agent": "agents", "path": str(dest), "reason": "已存在同名软链"})
        elif dest.exists():
            if os.path.realpath(dest) != src_real:
                conflicts.append({"slug": slug, "agent": "agents", "path": str(dest), "reason": "已存在同名目录，跳过覆盖"})
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(src_real, str(dest))
            imported_slugs.append(slug)

    # Re-collect global skills and symlink-sync across target CLIs
    all_items, global_roots, _ = _collect_all(db, home_dir=home)
    linked_count = 0
    already_synced = 0
    for it in all_items:
        if it.get("scope") != "global" or it.get("broken") or not it.get("enabled", True):
            continue
        if source_filter and it["slug"] not in imported_slugs:
            present_set = set(it.get("present_agents") or [])
            if not (source_filter & present_set):
                continue
        sync_targets = [t for t in targets if t in global_roots]
        res = _sync_item_to_targets(it, global_roots, sync_targets)
        linked_count += len(res["created"])
        already_synced += len(res["already_synced"])
        conflicts.extend(res["conflicts"])

    updated_listing = list_skills(db, home_dir=home)
    return {
        "ok": True,
        "targets": targets,
        "imported_count": len(imported_slugs),
        "imported_slugs": imported_slugs[:60],
        "linked_count": linked_count,
        "already_synced": already_synced,
        "conflict_count": len(conflicts),
        "conflicts": conflicts[:40],
        "migration": updated_listing["migration"],
        "summary": updated_listing["summary"],
    }
