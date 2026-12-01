"""Structured report & AI visual-review brief generator."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def build_summary(
    branch_results: list[dict[str, Any]],
    *,
    wall_ms: int,
    workers: int,
    out_dir: str,
) -> dict[str, Any]:
    serial_ms = sum(int(b.get("duration_ms") or 0) for b in branch_results)
    speedup = round(serial_ms / wall_ms, 2) if wall_ms > 0 else 1.0

    all_findings: list[dict[str, Any]] = []
    for b in branch_results:
        all_findings.extend(b.get("findings") or [])

    counts = {"P0": 0, "P1": 0, "P2": 0}
    for f in all_findings:
        sev = str(f.get("severity") or "P2")
        if sev in counts:
            counts[sev] += 1

    branch_counts = {
        "passed": sum(1 for b in branch_results if b.get("status") == "passed"),
        "warning": sum(1 for b in branch_results if b.get("status") == "warning"),
        "failed": sum(1 for b in branch_results if b.get("status") == "failed"),
    }

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "out_dir": str(out_dir),
        "workers": workers,
        "wall_ms": wall_ms,
        "serial_sum_ms": serial_ms,
        "parallel_speedup": speedup,
        "branch_counts": branch_counts,
        "finding_counts": counts,
        "branches": branch_results,
        "findings": all_findings,
    }


def render_markdown_report(summary: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# Veeco 并行全流程体验与规范走查报告")
    lines.append("")
    lines.append(f"- 生成时间：`{summary['generated_at']}`")
    lines.append(f"- 并行度：`{summary['workers']}` 个隔离进程")
    lines.append(
        f"- 耗时：墙钟 `{summary['wall_ms'] / 1000:.2f}s` vs 串行累计 `{summary['serial_sum_ms'] / 1000:.2f}s`（加速 `{summary['parallel_speedup']}x`）"
    )
    bc = summary["branch_counts"]
    fc = summary["finding_counts"]
    lines.append(f"- 分支状态：通过 `{bc['passed']}` / 告警 `{bc['warning']}` / 失败 `{bc['failed']}`")
    lines.append(f"- 自动探测问题：`P0={fc['P0']}` · `P1={fc['P1']}` · `P2={fc['P2']}`")
    lines.append("")

    if summary["findings"]:
        lines.append("## 自动探测发现（按严重度）")
        lines.append("")
        order = {"P0": 0, "P1": 1, "P2": 2}
        sorted_f = sorted(summary["findings"], key=lambda x: (order.get(x.get("severity", "P2"), 9), x.get("branch_id", "")))
        for item in sorted_f:
            ev = f" · 截图：`{item['evidence']}`" if item.get("evidence") else ""
            lines.append(
                f"- **[{item['severity']}]** `{item['branch_id']}/{item['step_slug']}` (`{item['rule']}`): {item['message']}{ev}"
            )
        lines.append("")

    lines.append("## 分支走查明细")
    lines.append("")
    for b in summary["branches"]:
        lines.append(f"### {b['id']} — {b['title']} (`{b['status']}`, `{b['duration_ms'] / 1000:.2f}s`)")
        lines.append("")
        lines.append(f"- 角色：{b['persona']}")
        lines.append(f"- 目标：{b['goal']}")
        lines.append(f"- 环境档位：`{b['env_profile']}`")
        if b.get("error"):
            lines.append(f"- 进程级异常：`{b['error']}`")
        lines.append("")
        for st in b.get("steps") or []:
            shot = f" · `{st['screenshot']}`" if st.get("screenshot") else ""
            note = f" — {' ; '.join(st['notes'])}" if st.get("notes") else ""
            lines.append(
                f"1. **[{st['status']}]** `{st['slug']}` ({st['viewport']}, `{st['duration_ms']}ms`): {st['label']}{note}{shot}"
            )
            if st.get("error"):
                lines.append(f"   - 错误：`{st['error']}`")
            for f in st.get("findings") or []:
                lines.append(f"   - 探测：[{f['severity']}] `{f['rule']}` {f['message']}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_ai_review_brief(summary: dict[str, Any]) -> str:
    """Generate a ready-to-use brief for human or multi-agent visual UX review."""
    lines: list[str] = []
    lines.append("# Veeco AI / 人工视觉与交互体验 Review 简报")
    lines.append("")
    lines.append("请逐分支使用 `read_file` 查看下方真实渲染截图，对照 `docs/设计规范.md` 与用户视角，从以下维度给出 P0 / P1 / P2 评审意见：")
    lines.append("1. **流畅度与路径摩擦**：是否存在多余点击、状态跳跃、死胡同、返回困难或引导不清。")
    lines.append("2. **信息层级与认知负担**：首屏重点是否清晰、文案与 CTA 是否直观、空态是否有下一步引导。")
    lines.append("3. **视觉与规范一致性**：主色调克制、暗/亮/Codex 皮肤对比度、弹层定位遮挡、对齐误差 `<= 1.5px`、移动端 `390x844` 零溢出。")
    lines.append("")
    for b in summary["branches"]:
        lines.append(f"## 分支：`{b['id']}` — {b['title']}")
        lines.append(f"- 角色：{b['persona']}")
        lines.append(f"- 评审重点：")
        for focus in b.get("review_focus") or []:
            lines.append(f"  - {focus}")
        lines.append("- 截图清单：")
        for st in b.get("steps") or []:
            if st.get("screenshot"):
                lines.append(f"  - `{st['screenshot']}` — {st['label']} (`{st['status']}`)")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_review_pack(summary: dict[str, Any], out_dir: Path) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "summary.json"
    report_path = out_dir / "report.md"
    brief_path = out_dir / "ai_review_brief.md"

    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    report_path.write_text(render_markdown_report(summary), encoding="utf-8")
    brief_path.write_text(render_ai_review_brief(summary), encoding="utf-8")
    return {
        "summary_json": str(summary_path),
        "report_md": str(report_path),
        "ai_review_brief_md": str(brief_path),
    }
