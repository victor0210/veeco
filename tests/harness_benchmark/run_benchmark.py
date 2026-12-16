"""CLI runner executing the full 4-architecture Gemini backtest and saving metrics JSON."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import statistics
import tempfile

from . import arch_baseline, arch_codex, arch_hybrid, arch_revfactory, common


def summarize_track1(rows: list[dict]) -> dict:
    n = len(rows) or 1
    lats = sorted(int(r.get("latency_ms") or 0) for r in rows)
    p50 = lats[len(lats) // 2] if lats else 0
    p95 = lats[min(len(lats) - 1, int(len(lats) * 0.95))] if lats else 0
    by_group = {}
    for g in ("L", "P", "T", "F"):
        sub = [r for r in rows if r["group"] == g]
        by_group[g] = {
            "outcome_ok": sum(1 for r in sub if r["outcome_ok"]),
            "full_ok": sum(1 for r in sub if r["full_ok"]),
            "total": len(sub),
        }
    return {
        "total": len(rows),
        "outcome_pass": sum(1 for r in rows if r["outcome_ok"]),
        "full_pass": sum(1 for r in rows if r["full_ok"]),
        "feedback_pass": sum(1 for r in rows if r["group"] == "F" and r["feedback_ok"]),
        "feedback_total": sum(1 for r in rows if r["group"] == "F"),
        "false_executions": sum(1 for r in rows if r["false_execution"]),
        "parse_errors": sum(int(r.get("parse_errors") or 0) for r in rows),
        "p50_ms": p50,
        "p95_ms": p95,
        "avg_calls": round(sum(int(r.get("calls") or 0) for r in rows) / n, 2),
        "avg_total_tokens": round(sum(int(r.get("total_tokens") or 0) for r in rows) / n, 1),
        "sum_total_tokens": sum(int(r.get("total_tokens") or 0) for r in rows),
        "by_group": by_group,
        "failed_ids": [r["id"] for r in rows if not r["full_ok"]],
    }


def summarize_track2(rows: list[dict]) -> dict:
    return {
        "total": len(rows),
        "passed": sum(1 for r in rows if r["ok"]),
        "scenarios": {r["scenario"]: {"ok": r["ok"], "calls": r.get("calls", 0), "tokens": r.get("total_tokens", 0), "latency_ms": r.get("latency_ms", 0)} for r in rows},
        "total_calls": sum(int(r.get("calls") or 0) for r in rows),
        "total_tokens": sum(int(r.get("total_tokens") or 0) for r in rows),
        "total_latency_ms": sum(int(r.get("latency_ms") or 0) for r in rows),
    }


def main():
    parser = argparse.ArgumentParser(description="Run 4-architecture Gemini backtest")
    parser.add_argument("--arches", default="A,B,C,D", help="Comma-separated A,B,C,D")
    parser.add_argument("--tracks", default="1,2", help="Comma-separated 1,2")
    parser.add_argument("--limit", type=int, default=0, help="Optional limit on Track 1 cases")
    parser.add_argument("--merge", action="store_true", help="Preserve existing architectures in --out JSON")
    parser.add_argument("--out", type=Path, default=Path(__file__).with_name("results") / "backtest_report.json")
    args = parser.parse_args()

    wanted = {x.strip().upper() for x in args.arches.split(",") if x.strip()}
    wanted_tracks = {x.strip() for x in args.tracks.split(",") if x.strip()}
    prov = common.gemini_provider_cfg()
    cases = common.load_track1_cases()
    if args.limit > 0:
        cases = cases[: args.limit]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    existing_arches = {}
    if args.merge and args.out.exists():
        try:
            existing_arches = json.loads(args.out.read_text(encoding="utf-8")).get("architectures") or {}
        except ValueError:
            existing_arches = {}
    report: dict = {
        "model": prov["model"],
        "effort": common.GEMINI_EFFORT,
        "track1_case_count": len(cases) if "1" in wanted_tracks else 0,
        "architectures": existing_arches,
    }

    with tempfile.TemporaryDirectory() as td:
        tmp_root = Path(td)

        if "A" in wanted:
            print("=== Running Arch A (baseline_veeco) ===", flush=True)
            t1_a = []
            if "1" in wanted_tracks:
                for idx, c in enumerate(cases, 1):
                    try:
                        r = arch_baseline.run_track1_case(c, tmp_root / "A_t1" / c["id"], prov)
                    except Exception as exc:
                        r = {"id": c["id"], "group": c["id"][0], "expected": c["expect"], "actual": "exception", "outcome_ok": False, "feedback_ok": False, "full_ok": False, "false_execution": False, "errors": [f"{type(exc).__name__}: {exc}"], "feedback_errors": [], "arch": "baseline_veeco", "latency_ms": 0, "calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "parse_errors": 1}
                    t1_a.append(r)
                    mark = "OK" if r["full_ok"] else f"FAIL({r['errors']}{r['feedback_errors']})"
                    print(f"  [A {idx}/{len(cases)}] {c['id']} -> {mark} ({r['calls']} calls, {r['latency_ms']}ms)", flush=True)
            t2_a = arch_baseline.run_track2_suite(tmp_root / "A_t2", prov) if "2" in wanted_tracks else []
            report["architectures"]["A_baseline_veeco"] = {
                "track1_summary": summarize_track1(t1_a),
                "track2_summary": summarize_track2(t2_a),
                "track1_cases": t1_a,
                "track2_cases": t2_a,
            }
            args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        if "B" in wanted:
            print("=== Running Arch B (codex_app_server) ===", flush=True)
            t1_b = []
            with arch_codex.CodexAppServerSession(prov) as cdx:
                print(f"  Codex app-server cold start: {cdx.cold_start_ms}ms", flush=True)
                if "1" in wanted_tracks:
                    for idx, c in enumerate(cases, 1):
                        try:
                            r = arch_codex.run_track1_case(cdx, c, tmp_root / "B_t1" / c["id"])
                        except Exception as exc:
                            r = {"id": c["id"], "group": c["id"][0], "expected": c["expect"], "actual": "exception", "outcome_ok": False, "feedback_ok": False, "full_ok": False, "false_execution": False, "errors": [f"{type(exc).__name__}: {exc}"], "feedback_errors": [], "arch": "codex_app_server", "latency_ms": 0, "calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "parse_errors": 1}
                        t1_b.append(r)
                        mark = "OK" if r["full_ok"] else f"FAIL({r['errors']}{r['feedback_errors']})"
                        print(f"  [B {idx}/{len(cases)}] {c['id']} -> {mark} ({r['calls']} calls, {r['latency_ms']}ms, {r['total_tokens']} tok)", flush=True)
                t2_b = arch_codex.run_track2_suite(cdx, tmp_root / "B_t2") if "2" in wanted_tracks else []
            report["architectures"]["B_codex_app_server"] = {
                "cold_start_ms": cdx.cold_start_ms,
                "track1_summary": summarize_track1(t1_b),
                "track2_summary": summarize_track2(t2_b),
                "track1_cases": t1_b,
                "track2_cases": t2_b,
            }
            args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        if "C" in wanted:
            print("=== Running Arch C (revfactory_orchestrated) ===", flush=True)
            t1_c = []
            if "1" in wanted_tracks:
                for idx, c in enumerate(cases, 1):
                    try:
                        r = arch_revfactory.run_track1_case(c, tmp_root / "C_t1" / c["id"], prov)
                    except Exception as exc:
                        r = {"id": c["id"], "group": c["id"][0], "expected": c["expect"], "actual": "exception", "outcome_ok": False, "feedback_ok": False, "full_ok": False, "false_execution": False, "errors": [f"{type(exc).__name__}: {exc}"], "feedback_errors": [], "arch": "revfactory_orchestrated", "latency_ms": 0, "calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "parse_errors": 1}
                    t1_c.append(r)
                    mark = "OK" if r["full_ok"] else f"FAIL({r['errors']}{r['feedback_errors']})"
                    print(f"  [C {idx}/{len(cases)}] {c['id']} -> {mark} ({r['calls']} calls, {r['latency_ms']}ms)", flush=True)
            t2_c = arch_revfactory.run_track2_suite(prov) if "2" in wanted_tracks else []
            report["architectures"]["C_revfactory_orchestrated"] = {
                "track1_summary": summarize_track1(t1_c),
                "track2_summary": summarize_track2(t2_c),
                "track1_cases": t1_c,
                "track2_cases": t2_c,
            }
            args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        if "D" in wanted:
            print("=== Running Arch D (hybrid_native_kernel) ===", flush=True)
            t1_d = []
            if "1" in wanted_tracks:
                for idx, c in enumerate(cases, 1):
                    try:
                        r = arch_hybrid.run_track1_case(c, tmp_root / "D_t1" / c["id"], prov)
                    except Exception as exc:
                        r = {"id": c["id"], "group": c["id"][0], "expected": c["expect"], "actual": "exception", "outcome_ok": False, "feedback_ok": False, "full_ok": False, "false_execution": False, "errors": [f"{type(exc).__name__}: {exc}"], "feedback_errors": [], "arch": "hybrid_native_kernel", "latency_ms": 0, "calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "parse_errors": 1}
                    t1_d.append(r)
                    mark = "OK" if r["full_ok"] else f"FAIL({r['errors']}{r['feedback_errors']})"
                    print(f"  [D {idx}/{len(cases)}] {c['id']} -> {mark} ({r['calls']} calls, {r['latency_ms']}ms)", flush=True)
            t2_d = arch_hybrid.run_track2_suite(prov, tmp_root / "D_t2") if "2" in wanted_tracks else []
            report["architectures"]["D_hybrid_native_kernel"] = {
                "track1_summary": summarize_track1(t1_d),
                "track2_summary": summarize_track2(t2_d),
                "track1_cases": t1_d,
                "track2_cases": t2_d,
            }
            args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("\n=== SUMMARY ===", flush=True)
    for k, v in report["architectures"].items():
        print(k, "Track1:", json.dumps(v["track1_summary"], ensure_ascii=False))
        print(k, "Track2:", json.dumps(v["track2_summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
