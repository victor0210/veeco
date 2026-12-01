"""Org-line-scoped remote SSH worker nodes (central SQLite authority, remote CLI + skills)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from . import skills
from .store import Problem, now, one, pack, uid

SSH_NODES_META_KEY = "ssh_nodes:v1"

_HOST_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
_USER_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_WORKDIR_RE = re.compile(r"^[~/A-Za-z0-9._-]{1,240}$")
_SAFE_CMD_RE = re.compile(r"^[A-Za-z0-9._:/\s-]{1,180}$")


def _load_nodes(db) -> list[dict]:
    row = db.execute("SELECT value FROM meta WHERE key=?", (SSH_NODES_META_KEY,)).fetchone()
    if not row or not row["value"]:
        return []
    try:
        items = json.loads(row["value"])
        if isinstance(items, list):
            return [x for x in items if isinstance(x, dict) and x.get("id")]
    except (ValueError, TypeError):
        pass
    return []


def _save_nodes(db, nodes: list[dict]) -> None:
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (SSH_NODES_META_KEY, pack(nodes[:30])),
    )


def _validate_node(payload: dict) -> dict:
    name = str(payload.get("name") or "").strip()[:60]
    line = str(payload.get("line") or "personal").strip()
    host = str(payload.get("host") or "").strip()
    user = str(payload.get("user") or "").strip()
    port = int(payload.get("port") or 22)
    workdir = str(payload.get("workdir") or "~").strip()
    cmd_template = str(payload.get("cmd_template") or "codex exec -").strip()
    if not name:
        raise Problem("节点名称不能为空")
    if not _HOST_RE.match(host):
        raise Problem("SSH 主机名格式无效（禁止空白或 Shell 特殊字符）")
    if user and not _USER_RE.match(user):
        raise Problem("SSH 用户名格式无效")
    if port < 1 or port > 65535:
        raise Problem("SSH 端口须在 1–65535 之间")
    if not _WORKDIR_RE.match(workdir):
        raise Problem("远程工作目录包含非法字符")
    if not _SAFE_CMD_RE.match(cmd_template):
        raise Problem("远程 CLI 命令模板包含非法元字符")
    return {
        "name": name,
        "line": line,
        "host": host,
        "user": user,
        "port": port,
        "workdir": workdir,
        "cmd_template": cmd_template,
        "enabled": bool(payload.get("enabled", True)),
    }


def list_nodes(db, *, line: str | None = None) -> list[dict]:
    nodes = _load_nodes(db)
    if line:
        return [n for n in nodes if n.get("line") == line]
    return nodes


def save_node(db, payload: dict) -> dict:
    clean = _validate_node(payload)
    one(db, "SELECT id FROM lines WHERE id=?", (clean["line"],))
    nodes = _load_nodes(db)
    node_id = str(payload.get("id") or "").strip()
    stamp = now()
    existing = next((n for n in nodes if n.get("id") == node_id), None) if node_id else None
    if existing:
        existing.update({**clean, "updated": stamp})
        rec = existing
    else:
        rec = {
            "id": node_id or ("ssh_" + uid()[:10]),
            **clean,
            "last_status": "unknown",
            "last_tested": 0,
            "last_error": "",
            "created": stamp,
            "updated": stamp,
        }
        nodes.append(rec)
    _save_nodes(db, nodes)
    return rec


def delete_node(db, node_id: str) -> dict:
    clean_id = str(node_id or "").strip()
    nodes = _load_nodes(db)
    next_nodes = [n for n in nodes if n.get("id") != clean_id]
    if len(next_nodes) == len(nodes):
        raise Problem("SSH 节点不存在", 404)
    _save_nodes(db, next_nodes)
    return {"deleted": True, "id": clean_id}


def _ssh_target(node: dict) -> str:
    return f"{node['user']}@{node['host']}" if node.get("user") else node["host"]


def _ssh_base_args(node: dict) -> list[str]:
    ssh_bin = shutil.which("ssh") or "ssh"
    return [
        ssh_bin,
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=8",
        "-p", str(int(node.get("port") or 22)),
        _ssh_target(node),
    ]


def probe_node_live(node: dict, *, runner_fn=None) -> tuple[str, str, str]:
    """Run SSH connectivity probe outside any SQLite transaction. Returns (status, platform, error)."""
    args = _ssh_base_args(node) + ["uname -sm"]
    if runner_fn is not None:
        rc, out, err = runner_fn(args, None)
    else:
        try:
            res = subprocess.run(args, capture_output=True, text=True, timeout=12, shell=False)
            rc, out, err = res.returncode, res.stdout, res.stderr
        except (OSError, subprocess.TimeoutExpired) as exc:
            rc, out, err = 1, "", str(exc)
    if rc == 0:
        return "ok", str(out or "").strip()[:80], ""
    return "error", "", str(err or f"exit {rc}").strip()[:240]


def apply_node_probe_result(db, node_id: str, status: str, platform_str: str, err_str: str) -> dict:
    nodes = _load_nodes(db)
    node = next((n for n in nodes if n.get("id") == node_id), None)
    if not node:
        raise Problem("SSH 节点不存在", 404)
    node["last_tested"] = now()
    node["last_status"] = status
    node["last_error"] = err_str
    if platform_str:
        node["platform"] = platform_str
    _save_nodes(db, nodes)
    return node


def test_node(db, node_id: str, *, runner_fn=None) -> dict:
    nodes = _load_nodes(db)
    node = next((n for n in nodes if n.get("id") == node_id), None)
    if not node:
        raise Problem("SSH 节点不存在", 404)
    status, plat, err_str = probe_node_live(node, runner_fn=runner_fn)
    return apply_node_probe_result(db, node_id, status, plat, err_str)


def collect_node_skill_files(db, node_id: str, store_root) -> tuple[dict, list[tuple[str, str]]]:
    nodes = _load_nodes(db)
    node = next((n for n in nodes if n.get("id") == node_id), None)
    if not node:
        raise Problem("SSH 节点不存在", 404)
    catalog = skills.scan_skills(db, store_root, line=node["line"])
    files: list[tuple[str, str]] = []
    for item in (catalog.get("skills") or [])[:12]:
        if item.get("disabled"):
            continue
        slug = re.sub(r"[^A-Za-z0-9._-]", "", str(item.get("slug") or ""))
        path_raw = str(item.get("path") or "")
        if not slug or not path_raw:
            continue
        skill_md = Path(path_raw)
        if not skill_md.is_file():
            continue
        files.append((slug, skill_md.read_text("utf-8", "replace")[:24000]))
    return node, files


def push_skill_files(node: dict, files: list[tuple[str, str]], *, runner_fn=None) -> dict:
    synced = []
    for slug, content in files:
        remote_cmd = f"mkdir -p ~/.agents/skills/{slug} && cat > ~/.agents/skills/{slug}/SKILL.md"
        args = _ssh_base_args(node) + [remote_cmd]
        if runner_fn is not None:
            rc, _, err = runner_fn(args, content)
        else:
            try:
                res = subprocess.run(args, input=content, capture_output=True, text=True, timeout=15, shell=False)
                rc, err = res.returncode, res.stderr
            except (OSError, subprocess.TimeoutExpired) as exc:
                rc, err = 1, str(exc)
        if rc != 0:
            raise Problem(f"同步 Skill `{slug}` 失败：{str(err or '')[:160]}", 502)
        synced.append(slug)
    return {"node_id": node["id"], "line": node["line"], "synced": synced, "count": len(synced)}


def sync_skills_to_node(db, node_id: str, store_root, *, runner_fn=None) -> dict:
    node, files = collect_node_skill_files(db, node_id, store_root)
    return push_skill_files(node, files, runner_fn=runner_fn)


def run_remote_cli(node: dict, prompt: str, *, runner_fn=None) -> dict:
    """Execute one bounded CLI stage on an authorized SSH worker while SQLite stays local."""
    cmd_tpl = str(node.get("cmd_template") or "codex exec -").strip()
    if not _SAFE_CMD_RE.match(cmd_tpl):
        raise Problem("远程 CLI 命令模板非法", 400)
    workdir = str(node.get("workdir") or "~").strip()
    if not _WORKDIR_RE.match(workdir):
        raise Problem("远程工作目录非法", 400)
    remote_cmd = f"cd {workdir} && {cmd_tpl}"
    args = _ssh_base_args(node) + [remote_cmd]
    if runner_fn is not None:
        rc, out, err = runner_fn(args, prompt)
    else:
        res = subprocess.run(args, input=prompt, capture_output=True, text=True, timeout=300, shell=False)
        rc, out, err = res.returncode, res.stdout, res.stderr
    if rc != 0:
        raise Problem(f"远程节点 `{node.get('name')}` 执行失败 ({rc})：{str(err or '')[:200]}", 502)
    return {"output": str(out or "").strip(), "node_id": node.get("id")}
