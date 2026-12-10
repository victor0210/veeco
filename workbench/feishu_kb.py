"""Three-tier privacy-first knowledge base and Feishu Write Jail for Veeco.

Privacy tiers (never violated):
- L1 ``local_private`` (default): Local SQLite + ``<store.root>/personal-kb/*.md`` (0600).
  All personal DMs, personal line pitfalls, and unredacted drafts land here by default
  and NEVER leave the machine automatically.
- L2 ``feishu_personal`` (optional): Dedicated personal root inside the user's own
  Feishu ``my_library`` (``Veeco 个人知识库``), visible only to the user.
- L3 ``feishu_team``: Dedicated top-level team root (``Veeco 协作空间``) inside a
  team Wiki space or Drive folder, guarded by a strict Write Jail that hard-blocks
  mutations to any token outside the registered Veeco root subtree and enforces
  deterministic sanitization before writing.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
from typing import Any

from . import ceo_channels, team_sanitizer
from .store import Problem, now, one, pack, rows, uid

SCHEMA = """
CREATE TABLE IF NOT EXISTS kb_spaces (
  id TEXT PRIMARY KEY,
  tier TEXT NOT NULL,
  org_id TEXT NOT NULL DEFAULT '',
  line_id TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL DEFAULT '',
  root_token TEXT NOT NULL DEFAULT '',
  root_url TEXT NOT NULL DEFAULT '',
  root_kind TEXT NOT NULL DEFAULT 'local',
  write_jail_enabled INTEGER NOT NULL DEFAULT 1,
  allowed_tokens_json TEXT NOT NULL DEFAULT '[]',
  last_sync_at INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_kb_spaces_tier ON kb_spaces(tier, org_id, line_id);

CREATE TABLE IF NOT EXISTS kb_entries (
  id TEXT PRIMARY KEY,
  tier TEXT NOT NULL DEFAULT 'local_private',
  space_id TEXT NOT NULL DEFAULT '',
  org_id TEXT NOT NULL DEFAULT '',
  line_id TEXT NOT NULL DEFAULT 'personal',
  kind TEXT NOT NULL DEFAULT 'pitfall',
  title TEXT NOT NULL,
  content_md TEXT NOT NULL,
  sanitized_preview_md TEXT NOT NULL DEFAULT '',
  redactions_json TEXT NOT NULL DEFAULT '[]',
  remote_token TEXT NOT NULL DEFAULT '',
  remote_url TEXT NOT NULL DEFAULT '',
  remote_rev INTEGER NOT NULL DEFAULT 0,
  local_file_path TEXT NOT NULL DEFAULT '',
  source_ref TEXT NOT NULL DEFAULT '',
  privacy_level TEXT NOT NULL DEFAULT 'private',
  promote_status TEXT NOT NULL DEFAULT 'none',
  validated_count INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_kb_entries_tier ON kb_entries(tier, line_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_kb_entries_source ON kb_entries(source_ref);
"""

VALID_TIERS = ("local_private", "feishu_personal", "feishu_team")
VALID_KINDS = ("pitfall", "decision", "chat_digest", "snapshot", "skill_draft")
TIER_TO_PRIVACY = {
    "local_private": "private",
    "feishu_personal": "personal_cloud",
    "feishu_team": "team_shared",
}

_CN_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_FEISHU_OPEN_ID_RE = re.compile(r"\bou_[A-Za-z0-9]{10,48}\b")
_FEISHU_CHAT_ID_RE = re.compile(r"\boc_[A-Za-z0-9]{10,48}\b")
_SLUG_RE = re.compile(r"[^a-z0-9_-]+")
_FEISHU_TOKEN_URL_RE = re.compile(r"/(?:docx|docs|wiki|folder)/([A-Za-z0-9_-]{8,80})")


def _json_loads(raw: Any, fallback: Any) -> Any:
    if not raw or not isinstance(raw, str):
        return fallback
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, type(fallback)):
            return parsed
    except (ValueError, TypeError):
        pass
    return fallback


def _parse_cli_json(stdout: str) -> dict[str, Any]:
    raw = str(stdout or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except ValueError:
        idx = raw.find("{")
        if idx >= 0:
            try:
                parsed = json.loads(raw[idx:])
                return parsed if isinstance(parsed, dict) else {}
            except ValueError:
                pass
    return {}


def _run_lark_cli(args: list[str], *, timeout: int = 25) -> dict[str, Any]:
    cli = ceo_channels._find_lark_cli()
    if not cli:
        raise Problem("本机未检测到 lark-cli，无法连接飞书知识库")
    cmd = [cli, *args]
    if "--json" not in cmd:
        cmd.append("--json")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Problem(f"调用飞书命令失败：{exc}")
    parsed = _parse_cli_json(proc.stdout)
    if proc.returncode != 0 or parsed.get("ok") is False:
        err = (
            str(parsed.get("error") or parsed.get("msg") or "")
            or (proc.stderr or proc.stdout or "").strip()[:220]
        )
        raise Problem(f"飞书文档接口返回错误：{err or '请检查飞书授权与文档权限'}")
    return parsed


def sanitize_for_team(content: str, title: str = "") -> dict[str, Any]:
    """Deterministically sanitize personal notes before promoting to L3 team KB."""
    clean_title, t_tags, t_sec = team_sanitizer.sanitize_text(title, limit=180)
    clean_body, b_tags, b_sec = team_sanitizer.sanitize_text(content, limit=12000)
    redactions: list[str] = list(t_tags) + list(b_tags)
    has_secret = bool(t_sec or b_sec)

    extra_rules: tuple[tuple[str, re.Pattern[str], str], ...] = (
        ("phone_number", _CN_PHONE_RE, "[REDACTED_PHONE]"),
        ("email_address", _EMAIL_RE, "[REDACTED_EMAIL]"),
        ("feishu_open_id", _FEISHU_OPEN_ID_RE, "[REDACTED_USER_ID]"),
        ("feishu_chat_id", _FEISHU_CHAT_ID_RE, "[REDACTED_CHAT_ID]"),
    )
    for tag, pat, repl in extra_rules:
        if pat.search(clean_title):
            clean_title = pat.sub(repl, clean_title)
            redactions.append(tag)
        if pat.search(clean_body):
            clean_body = pat.sub(repl, clean_body)
            redactions.append(tag)

    orig_lines = str(content or "").splitlines()
    clean_lines = clean_body.splitlines()
    diff_changes: list[dict[str, Any]] = []
    max_len = max(len(orig_lines), len(clean_lines))
    for i in range(max_len):
        o = orig_lines[i] if i < len(orig_lines) else ""
        c = clean_lines[i] if i < len(clean_lines) else ""
        if o != c:
            diff_changes.append({"line": i + 1, "before": o[:240], "after": c[:240]})
            if len(diff_changes) >= 24:
                break

    dedup = list(dict.fromkeys(redactions))
    return {
        "clean_title": clean_title,
        "clean_content": clean_body,
        "redactions": dedup,
        "has_sensitive_match": has_secret,
        "changed_count": len(diff_changes),
        "diff_changes": diff_changes,
    }


def _personal_kb_dir(store_root: Path | str) -> Path:
    d = Path(store_root) / "personal-kb"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    return d


def _safe_slug(text: str, fallback: str = "note") -> str:
    low = re.sub(r"[\s/\\]+", "-", str(text or "").strip().lower())
    cleaned = _SLUG_RE.sub("", low).strip("-_")
    return (cleaned[:36] or fallback)


def _write_local_private_md(store_root: Path | str, entry_id: str, title: str, content_md: str, *, kind: str, line_id: str) -> str:
    kb_dir = _personal_kb_dir(store_root)
    fname = f"{_safe_slug(title, kind)}-{entry_id[:8]}.md"
    target = kb_dir / fname
    header = (
        f"---\n"
        f"id: {entry_id}\n"
        f"tier: local_private\n"
        f"kind: {kind}\n"
        f"line_id: {line_id}\n"
        f"---\n\n"
        f"# {title}\n\n"
    )
    payload = (header + str(content_md or "").strip() + "\n").encode("utf-8")
    tmp = target.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, payload)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(tmp, 0o600)
    os.replace(tmp, target)
    return str(target)


def _hydrate_space(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["write_jail_enabled"] = bool(out.get("write_jail_enabled", 1))
    out["allowed_tokens"] = _json_loads(out.pop("allowed_tokens_json", "[]"), [])
    return out


def _hydrate_entry(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["redactions"] = _json_loads(out.pop("redactions_json", "[]"), [])
    out["validated_count"] = int(out.get("validated_count") or 0)
    out["remote_rev"] = int(out.get("remote_rev") or 0)
    return out


def ensure_local_private_space(db, store_root: Path | str) -> dict[str, Any]:
    row = db.execute("SELECT * FROM kb_spaces WHERE tier='local_private' ORDER BY created_at ASC LIMIT 1").fetchone()
    if row:
        return _hydrate_space(dict(row))
    sid = "kbsp_local_private"
    stamp = now()
    root_path = str(_personal_kb_dir(store_root))
    db.execute(
        """INSERT OR IGNORE INTO kb_spaces(
             id, tier, org_id, line_id, name, root_token, root_url, root_kind,
             write_jail_enabled, allowed_tokens_json, last_sync_at, created_at, updated_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            sid,
            "local_private",
            "",
            "",
            "本机私密知识库",
            "local_private_root",
            "",
            "local",
            1,
            pack([root_path]),
            stamp,
            stamp,
            stamp,
        ),
    )
    return _hydrate_space(dict(one(db, "SELECT * FROM kb_spaces WHERE id=?", (sid,))))


def assert_in_write_jail(db, space_id: str, target_token: str) -> dict[str, Any]:
    """Hard security guard: refuse any remote write outside the registered Veeco root subtree."""
    sid = str(space_id or "").strip()
    tok = str(target_token or "").strip()
    if not sid:
        raise Problem("写入围栏拦截：未指定 Veeco 专属目录空间", status=403)
    row = db.execute("SELECT * FROM kb_spaces WHERE id=?", (sid,)).fetchone()
    if not row:
        raise Problem("写入围栏拦截：目标知识库空间不存在", status=403)
    space = _hydrate_space(dict(row))
    if not space["write_jail_enabled"]:
        raise Problem("写入围栏安全异常：围栏保护未就绪，已拒绝写入", status=403)
    root_token = str(space.get("root_token") or "").strip()
    if not root_token:
        raise Problem("写入围栏拦截：该空间尚未绑定 Veeco 专属根目录", status=403)
    allowed = set(space.get("allowed_tokens") or [])
    allowed.add(root_token)
    if not tok or tok not in allowed:
        raise Problem(
            "写入围栏拦截：目标文档/目录不在 Veeco 专属目录子树内（组织原文档仅只读，严禁修改）",
            status=403,
        )
    return space


def register_jail_token(db, space_id: str, token: str) -> None:
    tok = str(token or "").strip()
    if not tok:
        return
    row = db.execute("SELECT allowed_tokens_json FROM kb_spaces WHERE id=?", (space_id,)).fetchone()
    if not row:
        return
    tokens = _json_loads(row["allowed_tokens_json"], [])
    if tok not in tokens:
        tokens.append(tok)
        db.execute(
            "UPDATE kb_spaces SET allowed_tokens_json=?, updated_at=? WHERE id=?",
            (pack(tokens[-500:]), now(), space_id),
        )


def list_feishu_wiki_spaces() -> list[dict[str, Any]]:
    """List Feishu Wiki spaces accessible to current authenticated user (read-only)."""
    parsed = _run_lark_cli(["wiki", "+space-list", "--as", "user", "--page-size", "30"], timeout=20)
    data = parsed.get("data") if isinstance(parsed.get("data"), dict) else {}
    raw_spaces = data.get("spaces") or data.get("items") or []
    out: list[dict[str, Any]] = []
    for sp in raw_spaces:
        if not isinstance(sp, dict):
            continue
        sid = str(sp.get("space_id") or "").strip()
        if not sid:
            continue
        out.append(
            {
                "space_id": sid,
                "name": str(sp.get("name") or sid).strip(),
                "description": str(sp.get("description") or "").strip(),
                "space_type": str(sp.get("space_type") or "").strip(),
                "visibility": str(sp.get("visibility") or "").strip(),
            }
        )
    return out


def _extract_token_from_input(raw_token_or_url: str) -> tuple[str, str]:
    raw = str(raw_token_or_url or "").strip()
    if not raw:
        return "", ""
    if raw.startswith("http://") or raw.startswith("https://"):
        m = _FEISHU_TOKEN_URL_RE.search(raw)
        if m:
            return m.group(1), raw
        return "", raw
    return raw, ""


def bind_or_init_feishu_space(
    store,
    *,
    tier: str,
    org_id: str = "",
    line_id: str = "",
    name: str = "",
    root_kind: str = "wiki",
    wiki_space_id: str = "",
    existing_token_or_url: str = "",
) -> dict[str, Any]:
    """Bind an existing Feishu root folder/wiki node or create a dedicated Veeco root."""
    t = str(tier or "").strip()
    if t not in ("feishu_personal", "feishu_team"):
        raise Problem("仅支持绑定或初始化个人飞书目录（L2）或团队飞书专属目录（L3）")
    default_name = "Veeco 个人知识库" if t == "feishu_personal" else "Veeco 协作空间"
    title = str(name or "").strip() or default_name
    kind = str(root_kind or "wiki").strip().lower()
    if kind not in ("wiki", "drive"):
        kind = "wiki"

    root_token = ""
    root_url = ""
    created_remote = False

    if existing_token_or_url.strip():
        tok, url = _extract_token_from_input(existing_token_or_url)
        if not tok:
            raise Problem("未能从输入中解析出飞书目录/文档 token，请粘贴完整的飞书云盘文件夹或知识库链接")
        root_token = tok
        root_url = url
        # Best-effort metadata inspection (read-only) when URL is supplied
        if url and ceo_channels._find_lark_cli():
            try:
                insp = _run_lark_cli(["drive", "+inspect", "--as", "user", "--url", url], timeout=15)
                idata = insp.get("data") if isinstance(insp.get("data"), dict) else {}
                root_token = str(idata.get("node_token") or idata.get("token") or idata.get("obj_token") or root_token)
                if idata.get("title") and not name:
                    title = str(idata.get("title"))
                if str(idata.get("type") or "").lower() == "folder":
                    kind = "drive"
            except Problem:
                pass
    else:
        # Auto-create dedicated top-level root inside user's personal library or team Wiki/Drive
        if t == "feishu_personal":
            if kind == "drive":
                res = _run_lark_cli(["drive", "+create-folder", "--as", "user", "--name", title], timeout=20)
                data = res.get("data") if isinstance(res.get("data"), dict) else {}
                root_token = str(data.get("token") or data.get("folder_token") or "").strip()
                root_url = str(data.get("url") or "").strip()
            else:
                res = _run_lark_cli(
                    [
                        "wiki",
                        "+node-create",
                        "--as",
                        "user",
                        "--space-id",
                        "my_library",
                        "--obj-type",
                        "docx",
                        "--title",
                        title,
                    ],
                    timeout=25,
                )
                data = res.get("data") if isinstance(res.get("data"), dict) else {}
                node = data.get("node") if isinstance(data.get("node"), dict) else data
                root_token = str(node.get("node_token") or node.get("obj_token") or data.get("document_id") or "").strip()
                root_url = str(node.get("url") or data.get("url") or "").strip()
            created_remote = True
        else:
            if kind == "wiki" and wiki_space_id.strip():
                res = _run_lark_cli(
                    [
                        "wiki",
                        "+node-create",
                        "--as",
                        "user",
                        "--space-id",
                        wiki_space_id.strip(),
                        "--obj-type",
                        "docx",
                        "--title",
                        title,
                    ],
                    timeout=25,
                )
                data = res.get("data") if isinstance(res.get("data"), dict) else {}
                node = data.get("node") if isinstance(data.get("node"), dict) else data
                root_token = str(node.get("node_token") or node.get("obj_token") or "").strip()
                root_url = str(node.get("url") or data.get("url") or "").strip()
            else:
                kind = "drive"
                res = _run_lark_cli(["drive", "+create-folder", "--as", "user", "--name", title], timeout=20)
                data = res.get("data") if isinstance(res.get("data"), dict) else {}
                root_token = str(data.get("token") or data.get("folder_token") or "").strip()
                root_url = str(data.get("url") or "").strip()
            created_remote = True
        if not root_token:
            raise Problem("飞书未返回专属目录 Token，请确认当前账号已开通飞书云文档/知识库权限")

    stamp = now()
    with store.tx() as db:
        existing = db.execute(
            "SELECT * FROM kb_spaces WHERE tier=? AND org_id=? AND line_id=? ORDER BY created_at ASC LIMIT 1",
            (t, str(org_id or ""), str(line_id or "")),
        ).fetchone()
        if existing:
            sid = existing["id"]
            tokens = _json_loads(existing["allowed_tokens_json"], [])
            if root_token not in tokens:
                tokens.append(root_token)
            db.execute(
                """UPDATE kb_spaces
                   SET name=?, root_token=?, root_url=?, root_kind=?, write_jail_enabled=1,
                       allowed_tokens_json=?, last_sync_at=?, updated_at=?
                   WHERE id=?""",
                (title, root_token, root_url, kind, pack(tokens), stamp, stamp, sid),
            )
        else:
            sid = "kbsp_" + uid()[:12]
            db.execute(
                """INSERT INTO kb_spaces(
                     id, tier, org_id, line_id, name, root_token, root_url, root_kind,
                     write_jail_enabled, allowed_tokens_json, last_sync_at, created_at, updated_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    sid,
                    t,
                    str(org_id or ""),
                    str(line_id or ""),
                    title,
                    root_token,
                    root_url,
                    kind,
                    1,
                    pack([root_token]),
                    stamp,
                    stamp,
                    stamp,
                ),
            )
        space = _hydrate_space(dict(one(db, "SELECT * FROM kb_spaces WHERE id=?", (sid,))))
    space["created_remote"] = created_remote
    return space


def create_entry(
    store,
    *,
    title: str,
    content_md: str,
    tier: str = "local_private",
    kind: str = "pitfall",
    line_id: str = "personal",
    org_id: str = "",
    space_id: str = "",
    source_ref: str = "manual",
    promote_status: str = "none",
    sync_remote: bool = False,
) -> dict[str, Any]:
    """Create a knowledge entry. Defaults strictly to L1 local_private."""
    t = str(tier or "local_private").strip()
    if t not in VALID_TIERS:
        raise Problem("无效的知识库隐私层级")
    k = str(kind or "pitfall").strip()
    if k not in VALID_KINDS:
        k = "pitfall"
    ttl = str(title or "").strip()[:180]
    body = str(content_md or "").strip()[:16000]
    if not ttl or not body:
        raise Problem("知识条目需要标题和正文内容")

    san = sanitize_for_team(body, ttl)
    # Hard privacy rule: any entry directly created in L3 team tier MUST be sanitized
    if t == "feishu_team":
        ttl = san["clean_title"] or ttl
        body = san["clean_content"] or body

    eid = "kbe_" + uid()[:14]
    stamp = now()
    local_path = ""
    if t == "local_private":
        local_path = _write_local_private_md(store.root, eid, ttl, body, kind=k, line_id=line_id or "personal")

    with store.tx() as db:
        resolved_space_id = str(space_id or "").strip()
        if not resolved_space_id:
            if t == "local_private":
                sp = ensure_local_private_space(db, store.root)
                resolved_space_id = sp["id"]
            else:
                sp_row = db.execute(
                    "SELECT id FROM kb_spaces WHERE tier=? ORDER BY updated_at DESC LIMIT 1",
                    (t,),
                ).fetchone()
                resolved_space_id = sp_row["id"] if sp_row else ""

        db.execute(
            """INSERT INTO kb_entries(
                 id, tier, space_id, org_id, line_id, kind, title, content_md,
                 sanitized_preview_md, redactions_json, remote_token, remote_url, remote_rev,
                 local_file_path, source_ref, privacy_level, promote_status, validated_count,
                 created_at, updated_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                eid,
                t,
                resolved_space_id,
                str(org_id or ""),
                str(line_id or "personal"),
                k,
                ttl,
                body,
                san["clean_content"],
                pack(san["redactions"]),
                "",
                "",
                0,
                local_path,
                str(source_ref or "manual"),
                TIER_TO_PRIVACY[t],
                str(promote_status or "none"),
                0,
                stamp,
                stamp,
            ),
        )
        entry = _hydrate_entry(dict(one(db, "SELECT * FROM kb_entries WHERE id=?", (eid,))))

    if sync_remote and t in ("feishu_personal", "feishu_team") and entry.get("space_id"):
        try:
            entry = sync_entry_to_feishu(store, eid)
        except Problem:
            pass
    return entry


def sync_entry_to_feishu(store, entry_id: str, *, target_token_override: str = "") -> dict[str, Any]:
    """Sync an L2 or L3 entry to Feishu strictly inside its Write Jail root."""
    with store.read() as db:
        entry = _hydrate_entry(dict(one(db, "SELECT * FROM kb_entries WHERE id=?", (entry_id,))))
        if entry["tier"] not in ("feishu_personal", "feishu_team"):
            raise Problem("仅个人飞书目录（L2）或团队公共目录（L3）条目支持同步到飞书", status=400)
        space_id = entry["space_id"]
        if not space_id:
            sp_row = db.execute(
                "SELECT id FROM kb_spaces WHERE tier=? ORDER BY updated_at DESC LIMIT 1",
                (entry["tier"],),
            ).fetchone()
            if not sp_row:
                raise Problem("尚未初始化或绑定对应的飞书专属目录，请先一键初始化目录", status=400)
            space_id = sp_row["id"]
        target_tok = str(target_token_override or entry.get("remote_token") or "").strip()
        space_row = db.execute("SELECT * FROM kb_spaces WHERE id=?", (space_id,)).fetchone()
        if not space_row:
            raise Problem("目标飞书目录空间不存在", status=404)
        space = _hydrate_space(dict(space_row))
        check_token = target_tok or str(space.get("root_token") or "").strip()
        assert_in_write_jail(db, space_id, check_token)

    # Extra defense-in-depth sanitization for L3 team docs
    title_to_write = entry["title"]
    body_to_write = entry["content_md"]
    if entry["tier"] == "feishu_team":
        san = sanitize_for_team(body_to_write, title_to_write)
        title_to_write = san["clean_title"] or title_to_write
        body_to_write = san["clean_content"]

    existing_remote = str(target_token_override or entry.get("remote_token") or "").strip()
    remote_token = existing_remote
    remote_url = str(entry.get("remote_url") or "")
    remote_rev = int(entry.get("remote_rev") or 0)

    if existing_remote:
        # Append-only update preserves human comments & manual edits
        res = _run_lark_cli(
            [
                "docs",
                "+update",
                "--as",
                "user",
                "--doc",
                existing_remote,
                "--command",
                "append",
                "--doc-format",
                "markdown",
                "--content",
                f"\n\n---\n\n### 增量更新\n\n{body_to_write}",
            ],
            timeout=30,
        )
        data = res.get("data") if isinstance(res.get("data"), dict) else {}
        doc = data.get("document") if isinstance(data.get("document"), dict) else data
        remote_rev = int(doc.get("revision_id") or (remote_rev + 1))
    else:
        cmd = [
            "docs",
            "+create",
            "--as",
            "user",
            "--doc-format",
            "markdown",
            "--title",
            title_to_write,
            "--content",
            body_to_write,
            "--parent-token",
            str(space["root_token"]),
        ]
        res = _run_lark_cli(cmd, timeout=30)
        data = res.get("data") if isinstance(res.get("data"), dict) else {}
        doc = data.get("document") if isinstance(data.get("document"), dict) else data
        remote_token = str(doc.get("document_id") or doc.get("node_token") or "").strip()
        remote_url = str(doc.get("url") or "").strip()
        remote_rev = int(doc.get("revision_id") or 1)
        if not remote_token:
            raise Problem("飞书文档创建成功但未返回 document_id")

    stamp = now()
    with store.tx() as db:
        register_jail_token(db, space_id, remote_token)
        db.execute(
            """UPDATE kb_entries
               SET space_id=?, remote_token=?, remote_url=?, remote_rev=?, updated_at=?
               WHERE id=?""",
            (space_id, remote_token, remote_url, remote_rev, stamp, entry_id),
        )
        db.execute("UPDATE kb_spaces SET last_sync_at=?, updated_at=? WHERE id=?", (stamp, stamp, space_id))
        return _hydrate_entry(dict(one(db, "SELECT * FROM kb_entries WHERE id=?", (entry_id,))))


def preview_promote(db, entry_id: str, *, target_tier: str = "feishu_team") -> dict[str, Any]:
    """Return sanitization diff preview before promoting an L1/L2 entry to L3 team KB."""
    t = str(target_tier or "feishu_team").strip()
    if t not in ("feishu_personal", "feishu_team"):
        raise Problem("目标晋升层级仅支持个人飞书目录（L2）或团队公共目录（L3）")
    entry = _hydrate_entry(dict(one(db, "SELECT * FROM kb_entries WHERE id=?", (entry_id,))))
    san = sanitize_for_team(entry["content_md"], entry["title"]) if t == "feishu_team" else {
        "clean_title": entry["title"],
        "clean_content": entry["content_md"],
        "redactions": [],
        "has_sensitive_match": False,
        "changed_count": 0,
        "diff_changes": [],
    }
    sp_row = db.execute(
        "SELECT * FROM kb_spaces WHERE tier=? ORDER BY updated_at DESC LIMIT 1",
        (t,),
    ).fetchone()
    target_space = _hydrate_space(dict(sp_row)) if sp_row else None
    return {
        "entry": entry,
        "target_tier": t,
        "target_space": target_space,
        "sanitized": san,
    }


def promote_entry(
    store,
    entry_id: str,
    *,
    target_tier: str = "feishu_team",
    target_space_id: str = "",
    edited_title: str | None = None,
    edited_content: str | None = None,
    sync_remote: bool = True,
) -> dict[str, Any]:
    """Promote an L1/L2 private entry into L2 personal cloud or L3 team shared KB."""
    t = str(target_tier or "feishu_team").strip()
    if t not in ("feishu_personal", "feishu_team"):
        raise Problem("目标晋升层级仅支持 feishu_personal 或 feishu_team")
    with store.read() as db:
        orig = _hydrate_entry(dict(one(db, "SELECT * FROM kb_entries WHERE id=?", (entry_id,))))
        if orig["tier"] == t:
            raise Problem("该条目已在目标层级中")
        sp_id = str(target_space_id or "").strip()
        if not sp_id:
            sp_row = db.execute(
                "SELECT id FROM kb_spaces WHERE tier=? ORDER BY updated_at DESC LIMIT 1",
                (t,),
            ).fetchone()
            sp_id = sp_row["id"] if sp_row else ""

    raw_title = edited_title if edited_title is not None and edited_title.strip() else orig["title"]
    raw_content = edited_content if edited_content is not None and edited_content.strip() else orig["content_md"]
    if t == "feishu_team":
        san = sanitize_for_team(raw_content, raw_title)
        final_title = san["clean_title"] or raw_title
        final_content = san["clean_content"]
        redactions = san["redactions"]
    else:
        final_title = raw_title
        final_content = raw_content
        redactions = []

    new_id = "kbe_" + uid()[:14]
    stamp = now()
    with store.tx() as db:
        db.execute(
            """INSERT INTO kb_entries(
                 id, tier, space_id, org_id, line_id, kind, title, content_md,
                 sanitized_preview_md, redactions_json, remote_token, remote_url, remote_rev,
                 local_file_path, source_ref, privacy_level, promote_status, validated_count,
                 created_at, updated_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                new_id,
                t,
                sp_id,
                orig["org_id"],
                orig["line_id"],
                orig["kind"],
                final_title,
                final_content,
                final_content,
                pack(redactions),
                "",
                "",
                0,
                "",
                f"promoted:{orig['id']}",
                TIER_TO_PRIVACY[t],
                "promoted",
                int(orig.get("validated_count") or 0),
                stamp,
                stamp,
            ),
        )
        db.execute(
            "UPDATE kb_entries SET promote_status='promoted', updated_at=? WHERE id=?",
            (stamp, orig["id"]),
        )
        promoted = _hydrate_entry(dict(one(db, "SELECT * FROM kb_entries WHERE id=?", (new_id,))))

    sync_error = ""
    if sync_remote and sp_id:
        try:
            promoted = sync_entry_to_feishu(store, new_id)
        except Problem as exc:
            sync_error = str(exc)

    return {"promoted": promoted, "source_id": orig["id"], "sync_error": sync_error}


def record_validation(db, entry_id: str) -> dict[str, Any]:
    """Increment reusable validation counter (feeds bidirectional learning -> Skill upgrade)."""
    stamp = now()
    row = one(db, "SELECT * FROM kb_entries WHERE id=?", (entry_id,))
    nxt = int(row["validated_count"] or 0) + 1
    p_status = row["promote_status"]
    if row["tier"] == "local_private" and nxt >= 2 and p_status == "none":
        p_status = "recommended"
    db.execute(
        "UPDATE kb_entries SET validated_count=?, promote_status=?, updated_at=? WHERE id=?",
        (nxt, p_status, stamp, entry_id),
    )
    return _hydrate_entry(dict(one(db, "SELECT * FROM kb_entries WHERE id=?", (entry_id,))))


def compile_skill_draft(store, entry_id: str, *, sync_remote: bool = False) -> dict[str, Any]:
    """Compile a validated team/local knowledge entry into a structured SKILL.md draft."""
    with store.read() as db:
        src = _hydrate_entry(dict(one(db, "SELECT * FROM kb_entries WHERE id=?", (entry_id,))))
    san = sanitize_for_team(src["content_md"], src["title"]) if src["tier"] == "feishu_team" else {
        "clean_title": src["title"],
        "clean_content": src["content_md"],
    }
    slug = _safe_slug(san["clean_title"], "team-skill")
    skill_md = (
        f"---\n"
        f"name: {slug}\n"
        f"description: {san['clean_title']} — 由 Veeco 经验库提炼编译的复用工作流\n"
        f"source_entry: {src['id']}\n"
        f"tier: {src['tier']}\n"
        f"---\n\n"
        f"# {san['clean_title']}\n\n"
        f"## 适用场景与触发条件\n\n"
        f"- 涉及 `{src['line_id']}` 相关任务或出现同类问题时优先召回。\n\n"
        f"## 标准操作与避坑要点\n\n"
        f"{san['clean_content']}\n\n"
        f"## 验收红线\n\n"
        f"- 遵循组织线隔离与最小权限原则；涉及外部写入前必须经人工确认。\n"
    )
    created = create_entry(
        store,
        title=f"SKILL · {san['clean_title']}",
        content_md=skill_md,
        tier=src["tier"],
        kind="skill_draft",
        line_id=src["line_id"],
        org_id=src["org_id"],
        space_id=src["space_id"],
        source_ref=f"skill_from:{src['id']}",
        promote_status="skill_published",
        sync_remote=sync_remote,
    )
    with store.tx() as db:
        db.execute(
            "UPDATE kb_entries SET promote_status='skill_published', updated_at=? WHERE id=?",
            (now(), src["id"]),
        )
    return created


def delete_entry(store, entry_id: str) -> dict[str, Any]:
    with store.tx() as db:
        row = one(db, "SELECT * FROM kb_entries WHERE id=?", (entry_id,))
        local_path = str(row["local_file_path"] or "")
        db.execute("DELETE FROM kb_entries WHERE id=?", (entry_id,))
    if local_path:
        try:
            p = Path(local_path).resolve()
            kb_dir = _personal_kb_dir(store.root).resolve()
            if p.is_file() and str(p).startswith(str(kb_dir)):
                p.unlink()
        except OSError:
            pass
    return {"ok": True, "deleted_id": entry_id}


def _reply_passage(body: str, questions: list[str], budget: int) -> str:
    """Pick complete original sentences addressing different questions within the read budget."""
    passages = [part.strip() for part in re.split(r"(?<=[。！？])|(?<=[.!?])\s+|\n+", body) if part.strip()]
    selected = set()
    for question in questions:
        words = set(re.findall(r"[a-z0-9_]{2,}", question.casefold()))
        words.update(re.findall(r"(?=([\u4e00-\u9fff]{2}))", question))
        best_index = None
        best_score = 0
        for index, part in enumerate(passages):
            if len(part) + bool(selected) > budget:
                continue
            lower = part.casefold()
            score = sum(word in lower for word in words)
            if score > best_score:
                best_index, best_score = index, score
        if best_index is not None and best_index not in selected:
            budget -= len(passages[best_index]) + bool(selected)
            selected.add(best_index)
    return "\n".join(passages[i] for i in sorted(selected))


def product_name_pattern(topic: str):
    # Slug boundaries distinguish Atlas from Atlas-Pro, including in Chinese prose.
    return re.compile(r"(?<![A-Za-z0-9_-])" + re.escape(topic) + r"(?![A-Za-z0-9_-])", re.I)


def recall_for_query(
    db,
    query: str,
    *,
    line_id: str = "",
    include_private: bool = False,
    limit: int = 3,
    max_chars: int = 500,
    questions: list[str] | None = None,
    topic: str = "",
) -> list[dict[str, Any]]:
    """Privacy-safe recall across KB tiers (honors 3-item / 500-char Read Gate)."""
    q = str(query or "").strip()
    tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9_]{2,}|[\u4e00-\u9fff]{2,4}", q)][:10]
    filters, args = [], []
    if line_id:
        filters.append("line_id=?")
        args.append(line_id)
    if not include_private:
        filters.append("tier='feishu_team'")
    if topic:
        matches = product_name_pattern(topic).search
        db.create_function("mentions_reply_product", 1, lambda value: int(bool(matches(value or ""))))
        filters.append("(mentions_reply_product(title) OR mentions_reply_product(content_md))")
    where = " WHERE " + " AND ".join(filters) if filters else ""
    cand_rows = rows(db, "SELECT * FROM kb_entries" + where + " ORDER BY updated_at DESC LIMIT ?",
                     (*args, 80 if include_private else 60))

    scored: list[tuple[int, dict[str, Any]]] = []
    for r in cand_rows:
        hay = f"{r['title']}\n{r['content_md']}".lower()
        score = sum(2 if tok in str(r["title"]).lower() else 1 for tok in tokens if tok in hay) if tokens else 1
        if topic:
            score += 1 + (len(tokens) * 2 + 1 if matches(r["title"]) else 0)
        if score > 0:
            scored.append((score, r))
    scored.sort(key=lambda pair: (pair[0], int(pair[1]["updated_at"] or 0)), reverse=True)

    out: list[dict[str, Any]] = []
    budget = max(120, int(max_chars))
    for _, r in scored[: max(1, min(limit, 5))]:
        body = str(r["content_md"] or "").strip()
        passage = _reply_passage(body, questions, min(180, budget)) if questions else ""
        excerpt = passage or body.replace("\n", " ")
        if len(excerpt) > min(180, budget):
            excerpt = excerpt[: min(179, budget)].rstrip() + "…"
        budget -= len(excerpt)
        out.append(
            {
                "id": r["id"],
                "tier": r["tier"],
                "kind": r["kind"],
                "title": r["title"],
                "excerpt": excerpt,
                "remote_url": r["remote_url"],
            }
        )
        if budget <= 40:
            break
    return out


def _default_local_private_space_view(store_root: Path | str) -> dict[str, Any]:
    root_path = str(Path(store_root) / "personal-kb")
    return {
        "id": "kbsp_local_private",
        "tier": "local_private",
        "org_id": "",
        "line_id": "",
        "name": "本机私密知识库",
        "root_token": "local_private_root",
        "root_url": "",
        "root_kind": "local",
        "write_jail_enabled": True,
        "allowed_tokens": [root_path],
        "last_sync_at": 0,
        "created_at": 0,
        "updated_at": 0,
    }


def overview(db, store_root: Path | str, *, tier: str = "", line_id: str = "") -> dict[str, Any]:
    """Return full 3-tier KB state for UI rendering (strictly read-only)."""
    spaces = [_hydrate_space(r) for r in rows(db, "SELECT * FROM kb_spaces ORDER BY tier ASC, updated_at DESC")]
    if not any(sp.get("tier") == "local_private" for sp in spaces):
        spaces.insert(0, _default_local_private_space_view(store_root))
    where = []
    params: list[Any] = []
    if tier in VALID_TIERS:
        where.append("tier=?")
        params.append(tier)
    if line_id:
        where.append("line_id=?")
        params.append(line_id)
    sql = "SELECT * FROM kb_entries"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY updated_at DESC LIMIT 80"
    entries = [_hydrate_entry(r) for r in rows(db, sql, tuple(params))]

    counts_rows = rows(db, "SELECT tier, count(*) AS cnt FROM kb_entries GROUP BY tier")
    counts = {t: 0 for t in VALID_TIERS}
    for r in counts_rows:
        if r["tier"] in counts:
            counts[r["tier"]] = int(r["cnt"] or 0)

    spaces_by_tier: dict[str, dict[str, Any] | None] = {t: None for t in VALID_TIERS}
    for sp in spaces:
        if sp["tier"] in spaces_by_tier and spaces_by_tier[sp["tier"]] is None:
            spaces_by_tier[sp["tier"]] = sp

    return {
        "spaces": spaces,
        "spaces_by_tier": spaces_by_tier,
        "entries": entries,
        "counts": counts,
        "write_jail_active": True,
    }
