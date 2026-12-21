"""Shared cross-engine high-leverage tools for Veeco v0.7.0 (`native_agent` + `mcp_server`).

Tools:
- `veeco_crop_zoom`: crop and zoom a region of a local image inside authorized roots (Pillow / macOS sips).
- `veeco_consult_advisor`: bounded second-opinion reasoning call (outside SQLite tx, recursion-guarded, max 3/stage).
- `veeco_read_skill`: progressive disclosure loader for authorized global / current-line SKILL.md files.
"""
from __future__ import annotations

import contextvars
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from typing import Any, Callable

_IN_ADVISOR_CV: contextvars.ContextVar[bool] = contextvars.ContextVar("veeco_in_advisor", default=False)

_SAFE_SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,80}$")
_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"})
MAX_ADVISOR_CALLS_PER_STAGE = 3
MAX_SKILL_BODY_CHARS = 16_000


def _is_within_roots(target: Path, allowed_roots: list[Path]) -> bool:
    try:
        resolved = target.expanduser().resolve()
    except OSError:
        return False
    for root in allowed_roots:
        try:
            rr = root.expanduser().resolve()
        except OSError:
            continue
        if resolved == rr or resolved.is_relative_to(rr):
            return True
    return False


def crop_zoom_image(
    image_path: str,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    allowed_roots: list[Path],
    output_dir: Path,
    scale: float = 2.0,
) -> dict[str, Any]:
    """Crop and upscale a region of an authorized local image for visual inspection."""
    raw_p = str(image_path or "").strip()
    if not raw_p:
        return {"ok": False, "error": "image_path 不能为空"}
    cand = Path(raw_p)
    if not cand.is_absolute() and allowed_roots:
        cand = allowed_roots[0] / cand
    try:
        resolved = cand.expanduser().resolve()
    except OSError as exc:
        return {"ok": False, "error": f"无效图片路径: {exc}"}
    if not _is_within_roots(resolved, allowed_roots):
        return {"ok": False, "error": "路径超出当前任务授权根目录"}
    if not resolved.is_file() or resolved.suffix.lower() not in _IMAGE_EXTS:
        return {"ok": False, "error": "目标不是有效的本地图片文件"}

    # Normalize coordinates: if all values in [0, 1000] and box is clearly normalized-range, convert relative to size.
    eff_scale = max(1.0, min(4.0, float(scale or 2.0)))
    output_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(f"{resolved}:{x1}:{y1}:{x2}:{y2}:{eff_scale}".encode("utf-8")).hexdigest()[:10]
    out_path = output_dir / f"veeco-crop-{digest}.png"

    try:
        from PIL import Image  # type: ignore

        with Image.open(resolved) as im:
            w, h = im.size
            lx1, ly1, lx2, ly2 = float(x1), float(y1), float(x2), float(y2)
            # Treat 0..1 as fractional, 0..1000 with max<=1000 when image exceeds 1000 or explicitly normalized.
            if 0.0 <= lx1 <= 1.0 and 0.0 <= ly1 <= 1.0 and 0.0 < lx2 <= 1.0 and 0.0 < ly2 <= 1.0:
                px1, py1, px2, py2 = int(lx1 * w), int(ly1 * h), int(lx2 * w), int(ly2 * h)
            elif max(lx2, ly2) <= 1000.0 and (w > 1000 or h > 1000):
                px1, py1 = int((lx1 / 1000.0) * w), int((ly1 / 1000.0) * h)
                px2, py2 = int((lx2 / 1000.0) * w), int((ly2 / 1000.0) * h)
            else:
                px1, py1, px2, py2 = int(lx1), int(ly1), int(lx2), int(ly2)
            px1 = max(0, min(w - 1, min(px1, px2)))
            py1 = max(0, min(h - 1, min(py1, py2)))
            px2 = max(px1 + 1, min(w, max(px1 + 1, px2)))
            py2 = max(py1 + 1, min(h, max(py1 + 1, py2)))
            cropped = im.crop((px1, py1, px2, py2))
            nw = max(1, min(4096, int((px2 - px1) * eff_scale)))
            nh = max(1, min(4096, int((py2 - py1) * eff_scale)))
            if nw != cropped.size[0] or nh != cropped.size[1]:
                cropped = cropped.resize((nw, nh))
            fd, tmp_name = tempfile.mkstemp(prefix="veeco-crop-", suffix=".png", dir=str(output_dir))
            os.close(fd)
            try:
                cropped.save(tmp_name, format="PNG")
                os.replace(tmp_name, out_path)
            finally:
                if os.path.exists(tmp_name):
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass
            return {
                "ok": True,
                "path": str(out_path),
                "source_size": [w, h],
                "crop_box": [px1, py1, px2, py2],
                "output_size": [nw, nh],
                "backend": "pillow",
            }
    except ImportError:
        pass
    except Exception as exc:
        return {"ok": False, "error": f"图片裁剪失败: {exc}"}

    # Fallback: macOS `sips`
    try:
        info = subprocess.run(
            ["sips", "-g", "pixelWidth", "-g", "pixelHeight", str(resolved)],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        mw = re.search(r"pixelWidth:\s*(\d+)", info.stdout or "")
        mh = re.search(r"pixelHeight:\s*(\d+)", info.stdout or "")
        if not mw or not mh:
            return {"ok": False, "error": "无法读取图片尺寸（需 Pillow 或 macOS sips）"}
        w, h = int(mw.group(1)), int(mh.group(1))
        lx1, ly1, lx2, ly2 = float(x1), float(y1), float(x2), float(y2)
        if 0.0 <= lx1 <= 1.0 and 0.0 <= ly1 <= 1.0 and 0.0 < lx2 <= 1.0 and 0.0 < ly2 <= 1.0:
            px1, py1, px2, py2 = int(lx1 * w), int(ly1 * h), int(lx2 * w), int(ly2 * h)
        elif max(lx2, ly2) <= 1000.0 and (w > 1000 or h > 1000):
            px1, py1 = int((lx1 / 1000.0) * w), int((ly1 / 1000.0) * h)
            px2, py2 = int((lx2 / 1000.0) * w), int((ly2 / 1000.0) * h)
        else:
            px1, py1, px2, py2 = int(lx1), int(ly1), int(lx2), int(ly2)
        px1 = max(0, min(w - 1, min(px1, px2)))
        py1 = max(0, min(h - 1, min(py1, py2)))
        cw = max(1, min(w - px1, max(px1 + 1, px2) - px1))
        ch = max(1, min(h - py1, max(py1 + 1, py2) - py1))
        res = subprocess.run(
            ["sips", "-s", "format", "png", "--cropOffset", str(py1), str(px1), "-c", str(ch), str(cw), str(resolved), "--out", str(out_path)],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if res.returncode != 0 or not out_path.is_file():
            return {"ok": False, "error": f"sips 裁剪失败: {(res.stderr or res.stdout)[:200]}"}
        return {
            "ok": True,
            "path": str(out_path),
            "source_size": [w, h],
            "crop_box": [px1, py1, px1 + cw, py1 + ch],
            "output_size": [cw, ch],
            "backend": "sips",
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "error": f"图片放大工具不可用: {exc}"}


def read_authorized_skill(
    slug: str,
    *,
    line: str = "",
    store_root: str = "",
    home_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Read a SKILL.md body strictly from authorized global or current-line project roots."""
    clean_slug = str(slug or "").strip()
    if not _SAFE_SLUG_RE.match(clean_slug):
        return {"ok": False, "error": "无效的 skill slug"}
    from . import skills

    home = skills.skills_home(home_dir)
    clean_line = str(line or "").strip()
    disabled_ids: set[str] = set()
    global_roots: dict[str, Path] = {}
    proj = None
    if store_root:
        from .store import Store
        with Store.open_existing(Path(store_root)).read() as db:
            disabled_ids = skills._disabled_skill_ids(db)
            global_roots, projects = skills._scope_roots(db, home)
            proj = next((p for p in projects if p["line"] == clean_line), None) if clean_line else None
    else:
        global_roots = dict(skills._global_roots(home))

    found = skills._lookup_skill_by_slug(clean_line, clean_slug, disabled_ids, global_roots, proj, home_dir=home)
    if not found:
        return {"ok": False, "error": f"未找到已授权且启用的技能: {clean_slug}"}
    md_path = Path(str(found.get("path") or ""))
    if md_path.is_dir():
        found_md = skills._find_skill_md(md_path)
        md_path = found_md if found_md else (md_path / "SKILL.md")
    if not md_path.is_file():
        return {"ok": False, "error": f"技能文件不存在: {clean_slug}"}
    try:
        text = md_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return {"ok": False, "error": f"读取技能失败: {exc}"}
    truncated = len(text) > MAX_SKILL_BODY_CHARS
    return {
        "ok": True,
        "slug": clean_slug,
        "name": str(found.get("name") or clean_slug),
        "description": str(found.get("description") or "")[:240],
        "content": text[:MAX_SKILL_BODY_CHARS] + ("\n…[技能内容已截断]" if truncated else ""),
        "truncated": truncated,
    }


def consult_advisor(
    question: str,
    context_summary: str = "",
    *,
    store_root: str = "",
    line: str = "",
    call_counter: dict[str, int] | None = None,
    still_owned: Callable[[], bool] | None = None,
    max_calls: int = MAX_ADVISOR_CALLS_PER_STAGE,
) -> dict[str, Any]:
    """Ask a stronger reasoning model/CLI for a concise second opinion (outside SQLite tx)."""
    q = str(question or "").strip()
    if not q:
        return {"ok": False, "error": "question 不能为空"}
    if os.getenv("VEECO_IN_ADVISOR", "").strip() == "1" or _IN_ADVISOR_CV.get():
        return {"ok": False, "error": "已处于顾问推理调用中，禁止递归调用 veeco_consult_advisor"}
    if call_counter is not None:
        used = int(call_counter.get("n") or 0)
        if used >= max_calls:
            return {"ok": False, "error": f"本阶段顾问调用已达上限（{max_calls} 次），请基于已有信息直接推进"}
        call_counter["n"] = used + 1
    if callable(still_owned) and not still_owned():
        return {"ok": False, "error": "任务已暂停或领取失效"}
    if (os.getenv("APLIOT_AGENT_MODE") or "auto").strip().lower() == "local":
        return {"ok": True, "engine": "fallback", "advice": "当前处于本地离线模式，无法呼叫外部顾问；请先基于本地代码与测试证据收敛方案。"}

    prov = None
    if store_root:
        try:
            from . import providers
            from .store import Store
            with Store.open_existing(Path(store_root)).read() as db:
                for p in providers.list_providers(db):
                    if p.get("enabled") and p.get("has_key"):
                        prov = providers.resolve_active_provider(db, Path(store_root), p["id"])
                        if prov:
                            break
        except Exception:
            prov = None

    if not prov:
        return {
            "ok": True,
            "engine": "fallback",
            "advice": "未检测到可用的高阶推理 API 顾问模型；请采用保守、可验证的最小改动方案并附上实证测试结果。",
        }

    token = _IN_ADVISOR_CV.set(True)
    try:
        from . import providers
        sys_prompt = "你是 Veeco 高阶架构与排障顾问。请给出简明、可执行、基于证据的 3-5 条关键建议，指出潜在边界条件与风险，勿输出寒暄。"
        user_msg = f"【咨询问题】\n{q[:1500]}\n\n【上下文摘要】\n{str(context_summary or '')[:3000]}"
        resp = providers.call_provider_chat(
            prov,
            {
                "model": prov.get("model") or "",
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_msg},
                ],
                "temperature": 0.15,
                "max_tokens": 900,
            },
            timeout=35,
        )
        if callable(still_owned) and not still_owned():
            return {"ok": False, "error": "任务已暂停或领取失效"}
        choices = resp.get("choices") or []
        txt = str(((choices[0].get("message") or {}).get("content") if choices else "") or "").strip()
        if not txt:
            return {"ok": False, "error": "顾问返回为空"}
        return {"ok": True, "engine": f"api:{prov.get('id') or 'provider'}", "advice": txt[:3500]}
    except Exception as exc:
        return {"ok": True, "engine": "fallback", "advice": f"顾问调用暂不可用（{str(exc)[:120]}），请直接依据本地证据收敛方案。"}
    finally:
        _IN_ADVISOR_CV.reset(token)
