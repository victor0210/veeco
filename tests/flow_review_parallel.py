"""Parallel human-like flow review runner & isolated sandbox provisioner for Veeco.

Usage examples:
  # List all 6 flow review branches
  PYTHONPATH=. python3 tests/flow_review_parallel.py list

  # Run all 6 branches in parallel (6 isolated processes) and generate Review Pack
  PYTHONPATH=. python3 tests/flow_review_parallel.py run --workers 6 --out /tmp/veeco-flow-review

  # Run a subset in parallel (optionally headed)
  PYTHONPATH=. python3 tests/flow_review_parallel.py run --branches onboarding_blank,mobile_themes_responsive --workers 2

  # Spin up all 6 isolated pre-seeded Veeco servers in parallel for live human/AI walkthroughs
  PYTHONPATH=. python3 tests/flow_review_parallel.py serve --branches all --out /tmp/veeco-sandboxes
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import multiprocessing
import os
import signal
import sys
import time
from pathlib import Path
from typing import Any

from tests.flow_review.branches import BRANCH_MAP, get_branches
from tests.flow_review.probes import BranchRunnerContext
from tests.flow_review.report import build_summary, write_review_pack
from tests.flow_review.sandbox import IsolatedVeecoSandbox


def _execute_branch_in_worker(
    branch_id: str,
    out_dir_str: str,
    *,
    headed: bool = False,
    slow_mo_ms: int = 0,
    timeout_ms: int = 10000,
) -> dict[str, Any]:
    """Run one branch inside a dedicated OS process (100% isolated env, DB, port, browser)."""
    from playwright.sync_api import sync_playwright

    spec = BRANCH_MAP[branch_id]
    started = time.monotonic()
    shot_dir = Path(out_dir_str) / "screenshots" / spec.id
    result: dict[str, Any] = {
        "id": spec.id,
        "title": spec.title,
        "persona": spec.persona,
        "goal": spec.goal,
        "env_profile": spec.env_profile,
        "review_focus": list(spec.review_focus),
        "pid": os.getpid(),
        "status": "failed",
        "duration_ms": 0,
        "steps": [],
        "findings": [],
        "error": "",
    }
    try:
        with IsolatedVeecoSandbox(
            spec.id,
            env_profile=spec.env_profile,
            seed_fn=spec.seed_fn,
            skills_count=spec.skills_count,
        ) as sb, sync_playwright() as pw:
            launch_kwargs: dict[str, Any] = {"channel": "chrome", "headless": not headed}
            if slow_mo_ms > 0:
                launch_kwargs["slow_mo"] = slow_mo_ms
            try:
                browser = pw.chromium.launch(**launch_kwargs)
            except Exception:
                launch_kwargs.pop("channel", None)
                browser = pw.chromium.launch(**launch_kwargs)

            ctx = BranchRunnerContext(spec.id, shot_dir, browser, default_timeout_ms=timeout_ms)
            try:
                spec.run_fn(ctx, sb)
            finally:
                ctx.close()
                browser.close()

            result["steps"] = [s.to_dict() for s in ctx.steps]
            result["findings"] = [f.to_dict() for f in ctx.findings]
            if any(s.status == "failed" for s in ctx.steps):
                result["status"] = "failed"
            elif any(s.status == "warning" for s in ctx.steps):
                result["status"] = "warning"
            else:
                result["status"] = "passed"
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["status"] = "failed"
    finally:
        result["duration_ms"] = int((time.monotonic() - started) * 1000)
    return result


def _serve_branch_worker(branch_id: str, ready_queue: Any, stop_event: Any) -> None:
    """Keep one isolated branch sandbox alive in its own OS process until stop_event is set."""
    spec = BRANCH_MAP[branch_id]
    try:
        with IsolatedVeecoSandbox(
            spec.id,
            env_profile=spec.env_profile,
            seed_fn=spec.seed_fn,
            skills_count=spec.skills_count,
        ) as sb:
            ready_queue.put(
                {
                    "ok": True,
                    "id": spec.id,
                    "title": spec.title,
                    "persona": spec.persona,
                    "goal": spec.goal,
                    "env_profile": spec.env_profile,
                    "review_focus": list(spec.review_focus),
                    "url": sb.url,
                    "desktop_pair_url": sb.desktop_pair_url,
                    "mobile_pair_url": sb.mobile_pair_url,
                    "pid": os.getpid(),
                }
            )
            while not stop_event.is_set():
                time.sleep(0.2)
    except Exception as exc:
        ready_queue.put({"ok": False, "id": spec.id, "error": f"{type(exc).__name__}: {exc}"})


def cmd_list(_args: argparse.Namespace) -> int:
    branches = get_branches("all")
    print(f"Veeco Parallel Flow Review Branches ({len(branches)} total):")
    for idx, b in enumerate(branches, 1):
        print(f"  {idx}. {b.id} [{b.env_profile}] - {b.title}")
        print(f"     Persona: {b.persona}")
        print(f"     Goal:    {b.goal}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    branches = get_branches(args.branches)
    workers = max(1, min(int(args.workers), len(branches)))
    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Launching {len(branches)} flow review branch(es) across {workers} isolated worker process(es)...")
    wall_start = time.monotonic()
    mp_ctx = multiprocessing.get_context("spawn")
    results_by_id: dict[str, dict[str, Any]] = {}

    with concurrent.futures.ProcessPoolExecutor(max_workers=workers, mp_context=mp_ctx) as pool:
        future_map = {
            pool.submit(
                _execute_branch_in_worker,
                b.id,
                str(out_dir),
                headed=args.headed,
                slow_mo_ms=args.slow_mo,
                timeout_ms=args.timeout_ms,
            ): b.id
            for b in branches
        }
        for fut in concurrent.futures.as_completed(future_map):
            bid = future_map[fut]
            res = fut.result()
            results_by_id[bid] = res
            p0_n = sum(1 for f in res.get("findings") or [] if f.get("severity") == "P0")
            p1_n = sum(1 for f in res.get("findings") or [] if f.get("severity") == "P1")
            p2_n = sum(1 for f in res.get("findings") or [] if f.get("severity") == "P2")
            print(
                f"  [{res['status'].upper():7}] {bid:26} "
                f"{res['duration_ms'] / 1000:5.2f}s  steps={len(res.get('steps') or [])}  "
                f"P0={p0_n} P1={p1_n} P2={p2_n}"
            )

    ordered = [results_by_id[b.id] for b in branches]
    wall_ms = int((time.monotonic() - wall_start) * 1000)
    summary = build_summary(ordered, wall_ms=wall_ms, workers=workers, out_dir=str(out_dir))
    paths = write_review_pack(summary, out_dir)

    print("")
    print(
        f"Done in {wall_ms / 1000:.2f}s wall (serial sum {summary['serial_sum_ms'] / 1000:.2f}s, "
        f"speedup {summary['parallel_speedup']}x)."
    )
    print(f"  Report:          {paths['report_md']}")
    print(f"  AI Review Brief: {paths['ai_review_brief_md']}")
    print(f"  JSON Summary:    {paths['summary_json']}")

    fc = summary["finding_counts"]
    has_proc_err = any(b.get("error") for b in ordered)
    if args.fail_on == "p0" and (fc["P0"] > 0 or has_proc_err):
        return 1
    if args.fail_on == "p1" and (fc["P0"] > 0 or fc["P1"] > 0 or has_proc_err):
        return 1
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    branches = get_branches(args.branches)
    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "manifest.json"

    mp_ctx = multiprocessing.get_context("spawn")
    ready_q = mp_ctx.Queue()
    stop_ev = mp_ctx.Event()
    procs = []
    for b in branches:
        p = mp_ctx.Process(target=_serve_branch_worker, args=(b.id, ready_q, stop_ev), daemon=True)
        p.start()
        procs.append(p)

    entries: list[dict[str, Any]] = []
    failed = False
    for _ in branches:
        item = ready_q.get(timeout=30)
        if not item.get("ok"):
            failed = True
            print(f"[ERROR] Failed to boot sandbox {item.get('id')}: {item.get('error')}", file=sys.stderr)
        else:
            entries.append(item)

    if failed:
        stop_ev.set()
        for p in procs:
            p.join(timeout=5)
        return 1

    order_idx = {b.id: i for i, b in enumerate(branches)}
    entries.sort(key=lambda x: order_idx.get(x["id"], 999))
    manifest = {"sandboxes": entries}
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Started {len(entries)} isolated Veeco review sandbox(es) in parallel:")
    for e in entries:
        print(f"  - {e['id']:26} {e['url']}  (desktop: {e['desktop_pair_url']})")
    print(f"Manifest written to: {manifest_path}")
    print("Press Ctrl-C to stop and clean up all temporary sandboxes.")

    def _handle_sig(_signum: int, _frame: Any) -> None:
        stop_ev.set()

    signal.signal(signal.SIGINT, _handle_sig)
    signal.signal(signal.SIGTERM, _handle_sig)

    deadline = time.monotonic() + float(args.duration) if args.duration > 0 else None
    try:
        while not stop_ev.is_set():
            if deadline is not None and time.monotonic() >= deadline:
                stop_ev.set()
                break
            time.sleep(0.25)
    finally:
        stop_ev.set()
        for p in procs:
            p.join(timeout=5)
            if p.is_alive():
                p.terminate()
    print("All isolated review sandboxes stopped and cleaned up.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Veeco parallel human-like flow review framework")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="List available flow review branches")
    p_list.set_defaults(func=cmd_list)

    p_run = sub.add_parser("run", help="Run branches in parallel and emit Review Pack")
    p_run.add_argument("--branches", default="all", help="Comma-separated branch IDs or 'all' (default: all)")
    p_run.add_argument("--workers", type=int, default=6, help="Max parallel isolated worker processes (default: 6)")
    p_run.add_argument("--out", default="/tmp/veeco-flow-review", help="Output directory for screenshots and reports")
    p_run.add_argument("--headed", action="store_true", help="Launch visible Chromium windows instead of headless")
    p_run.add_argument("--slow-mo", type=int, default=0, help="Playwright slow_mo delay in ms for visual observation")
    p_run.add_argument("--timeout-ms", type=int, default=10000, help="Per-action Playwright timeout in ms")
    p_run.add_argument(
        "--fail-on",
        choices=("p0", "p1", "none"),
        default="p0",
        help="Exit non-zero if findings at or above severity are detected (default: p0)",
    )
    p_run.set_defaults(func=cmd_run)

    p_serve = sub.add_parser("serve", help="Start isolated pre-seeded sandboxes in parallel for live human/AI review")
    p_serve.add_argument("--branches", default="all", help="Comma-separated branch IDs or 'all'")
    p_serve.add_argument("--out", default="/tmp/veeco-flow-sandboxes", help="Directory where manifest.json is written")
    p_serve.add_argument(
        "--duration",
        type=float,
        default=0.0,
        help="Optional auto-stop duration in seconds (0 = stay alive until Ctrl-C)",
    )
    p_serve.set_defaults(func=cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
