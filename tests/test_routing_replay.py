"""Run the same offline scenario suite via unittest discovery or make routing-replay."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
from contextlib import closing
import tempfile
import unittest
from unittest.mock import patch

from routing_replay import (
    client_matrix, clients, execution_matrix, guard_matrix, intent_matrix, learning, scope_matrix,
    score_matrix, scoring, status_matrix, turns,
)

SUITES = {
    "N": ("语义委托与独立复核", intent_matrix),
    "T": ("秘书对话与交办", turns), "S": ("项目归属", scoring),
    "C": ("客户端请求", clients), "L": ("双向学习", learning),
    "D": ("跨轮只读范围", scope_matrix), "G": ("意图与协议边界", guard_matrix),
    "P": ("项目证据组合", score_matrix), "H": ("HTTP 请求组合", client_matrix),
    "E": ("执行与学习机制", execution_matrix), "Q": ("实时状态与归档", status_matrix),
}
CASES = [case for _, module in SUITES.values() for case in module.CASES]
BASE = json.loads(Path(__file__).with_name("routing_replay").joinpath("baseline.json").read_text())
LABELS = {key: name for key, (name, _) in SUITES.items()}


def classify(expected, actual, known):
    if known is None:
        return "通过" if actual == expected else "新增失败"
    if known[0] != expected:
        return "预期变更"
    if actual == expected:
        return "已修复待移出清单"
    return "已知失败" if actual == known[1] else "失败变化"


def replay():
    ids = {case.id for case in CASES}
    protected = {f"{prefix}{n:02d}" for prefix, count in BASE["protected"].items()
                 for n in range(1, count + 1)}
    missing = (protected | set(BASE["open"])) - ids
    if len({case.name for case in CASES}) != len(CASES):
        raise ValueError("存在重复场景名称")
    if len(ids) != len(CASES) or missing:
        raise ValueError(f"编号重复或缺少场景 {sorted(missing)}")
    results = {}
    connect = socket.socket.connect
    violations = []

    def local_connect(sock, address):
        if isinstance(address, tuple) and address[0] == "127.0.0.1":
            return connect(sock, address)
        violations.append("非回环连接")
        raise AssertionError(violations[-1])

    def no_process(*args, **kwargs):
        violations.append("外部进程")
        raise AssertionError(violations[-1])

    with (tempfile.TemporaryDirectory() as root,
          patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local", "APLIOT_DISABLE_LARK_PROBE": "1",
                                  "APLIOT_DISABLE_REMOTE_ACCESS": "1", "APLIOT_DISABLE_UPDATE_CHECK": "1",
                                  "HOME": root, "CODEX_HOME": root, "PATH": ""}, clear=True),
          # Empty HOME/PATH alone does not hide macOS app bundles or Homebrew.
          # Supply an explicit machine-independent discovery fixture; retain the
          # no-process gate so any actual execution attempt still fails the replay.
          patch("workbench.providers._cli_fallback_dirs", return_value=[]),
          patch("workbench.providers._CODEX_APP_BUNDLE_BINS", ()),
          patch.object(socket.socket, "connect", local_connect),
          patch.object(subprocess, "Popen", no_process)):
        for case in CASES:
            # Exceptions must fail even for known gaps. Do not normalize error text into a pass.
            try:
                actual = case.run()
                if violations:
                    raise AssertionError(violations)
            except Exception as exc:
                raise RuntimeError(f"{case.id} {case.name} 回放异常") from exc
            status = classify(case.expected, actual, BASE["open"].get(case.id))
            results[case.id] = dict(name=case.name, expected=case.expected, actual=actual, status=status)
    return results


def gate(results, strict=False):
    allowed = {"通过"} if strict else {"通过", "已知失败"}
    return [key for key, row in results.items() if row["status"] not in allowed]


def changes(before, after):
    for key in sorted(before.keys() | after.keys()):
        a, b = before.get(key), after.get(key)
        if a is None or b is None:
            yield key, "新增用例" if a is None else "用例缺失"
        elif (a["name"], a["expected"]) != (b["name"], b["expected"]):
            yield key, "口径变化"
        elif a["actual"] != b["actual"]:
            if b["actual"] == b["expected"]:
                yield key, "修复"
            elif a["actual"] == a["expected"]:
                yield key, "退化"
            else:
                yield key, "失败变化"


def summary(results):
    counts = Counter(r["status"] for r in results.values())
    return f"共 {len(results)} 项，" + "，".join(f"{k} {n}" for k, n in counts.items())


def describe(key, row):
    return f"{key} [{row['status']}] {row['name']}    期望「{row['expected']}」  实际「{row['actual']}」"


class RoutingReplayTests(unittest.TestCase):
    def test_no_unreviewed_change(self):
        results = replay()
        print("\n[调度回放] " + summary(results))
        for key, row in results.items():
            if row["status"] != "通过":
                print(describe(key, row))
        self.assertEqual(gate(results), [], "不能新增退化、改变失败形式或保留已修复的豁免")

    def test_gate_requires_exact_failures_and_explicit_promotion(self):
        known = ["核查", "追问"]
        for expected, actual, previous, status in (
            ("核查", "核查", None, "通过"), ("核查", "追问", None, "新增失败"),
            ("核查", "追问", known, "已知失败"), ("核查", "启动", known, "失败变化"),
            ("核查", "核查", known, "已修复待移出清单"), ("追问", "追问", known, "预期变更"),
        ):
            self.assertEqual(classify(expected, actual, previous), status)
            data = {"demo": {"status": status}}
            self.assertEqual(bool(gate(data)), status not in ("通过", "已知失败"))
            self.assertEqual(bool(gate(data, strict=True)), status != "通过")

    def test_optional_signals_count_only_adjacent_turns_in_active_thread(self):
        from routing_replay.signals import scan
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "demo.db"
            offer = json.dumps([{"kind": "inspect_project", "choices": [{"id": "a"}]}])
            with closing(sqlite3.connect(path, isolation_level=None)) as db:
                db.executescript("""
                    CREATE TABLE meta(key PRIMARY KEY, value);
                    INSERT INTO meta VALUES('veeco_bot:active_thread_id','t');
                    CREATE TABLE agent_messages(id INTEGER PRIMARY KEY, thread, role, content, cards, created);
                """)
                db.executemany("""INSERT INTO agent_messages(thread, role, content, cards, created)
                                    VALUES('t', ?, ?, ?, CAST(strftime('%s','now') AS INTEGER))""", [
                    ("user", "核查", "[]"), ("assistant", "提议", offer),
                    ("user", "yes", "[]"), ("assistant", "答复", "[]"),
                    ("user", "追问", "[]"), ("assistant", "提议", offer),
                    ("user", "好的", "[]"), ("assistant", "我在呀～ 直接发截图", "[]"),
                ])
                stats = scan(path, 1)
                self.assertEqual((stats["repeated"], stats["greeting_after_yes"]), (1, 1))
                db.execute("DELETE FROM meta WHERE key='veeco_bot:active_thread_id'")
                self.assertFalse(any(scan(path, 1).values()))

    def test_comparison_does_not_hide_offsetting_regression(self):
        passed = dict(name="样例", actual="A", expected="A")
        failed = dict(passed, actual="B")
        delta = dict(changes({"1": passed, "2": failed, "3": passed, "4": passed},
                             {"1": failed, "2": passed, "4": dict(passed, expected="B")}))
        self.assertEqual(delta, {"1": "退化", "2": "修复", "3": "用例缺失", "4": "口径变化"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", action="store_true", help="只列出分组统计和未达标项")
    parser.add_argument("--strict", action="store_true", help="任何未达标项都会导致失败")
    parser.add_argument("--json", type=Path, help="保存本次结果，供后续对比")
    parser.add_argument("--compare", type=Path, help="与历史 JSON 结果逐项比较")
    args = parser.parse_args()
    results = replay()
    print("离线调度回放，基线 " + BASE["revision"])
    for group, name in LABELS.items():
        subset = {k: r for k, r in results.items() if k.startswith(group)}
        print(f"\n{name}  {summary(subset)}")
        for key, row in subset.items():
            if not args.summary or row["status"] != "通过":
                print(describe(key, row))
    failed = bool(gate(results, args.strict))
    if args.compare:
        before = json.loads(args.compare.read_text())
        print("\n与 " + before["revision"] + " 对比")
        delta = dict(changes(before["cases"], results))
        for key, effect in delta.items():
            if not args.summary or effect != "新增用例":
                print(key, effect)
            if effect not in ("修复", "新增用例"):
                failed = True
        print("，".join(f"{k} {v}" for k, v in Counter(delta.values()).items()) or "逐项一致")
    if args.json:
        if args.compare and args.json.resolve() == args.compare.resolve():
            parser.error("请另存结果，保留原对照文件")
        head = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
        payload = dict(revision=head, baseline=BASE["revision"], groups=LABELS, cases=results)
        args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    print("\n" + summary(results))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
