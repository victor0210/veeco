"""Offline feedback loops. Only synthetic tasks in a fresh store are confirmed."""
from contextlib import contextmanager
from tempfile import TemporaryDirectory

from workbench import learning, store

from .model import Case


@contextmanager
def _database():
    with TemporaryDirectory() as root, store.Store(root).tx() as db:
        db.execute("INSERT INTO lines(id,name) VALUES('other','另一项目')")
        yield db


def _task(db, line="personal", agent="auto"):
    tid = store.create_candidate(db, {
        "line": line, "flow": "brief", "agent": agent, "title": "核对导入样例的空值处理",
    })
    store.confirm(db, [{"id": tid, "version": 1}])
    return store.one(db, "SELECT * FROM candidates WHERE id=?", (tid,))


def _record_failure(db):
    task = _task(db)
    learning.observe(db, {**task, "stage": 0, "runner": "codex"}, False, "模拟执行失败")
    db.execute("UPDATE tasks SET status='done' WHERE id=?", (task["id"],))


def _ranking():
    with _database() as db:
        _record_failure(db)
        scopes = [("personal", "brief", 0), ("other", "brief", 0),
                  ("personal", "build", 0), ("personal", "brief", 1)]
        return " / ".join(learning.choose(db, *scope, {"codex", "claude"}) for scope in scopes)


def _manual_choice():
    with _database() as db:
        _record_failure(db)
        task = _task(db, agent="codex")
        job = store.claim(db, {"codex", "claude"})
        if not job or job["id"] != task["id"]:
            return "未领取指定任务"
        return job["runner"]


def _reject(db, task, reason="导入样例须覆盖空值和空字符串"):
    store.event(db, task["id"], "rejected", reason)
    learning.settle_tip(db, task["id"])


def _learning_off():
    with _database() as db:
        _record_failure(db)
        _reject(db, _task(db))
        task = _task(db)

        def decision():
            agent = learning.choose(db, "personal", "brief", 0, {"codex", "claude"})
            _, trace = learning.select_task_memory(db, task)
            return agent + (" 有检查项" if any(t["kind"] == "tip" for t in trace) else " 无检查项")

        before = decision()
        db.execute("UPDATE lines SET learn=0 WHERE id='personal'")
        return before + " / " + decision()


def _reclaim():
    with _database() as db:
        _reject(db, _task(db))
        task = _task(db)
        tips = [learning.prompt_tip(db, task) for _ in range(3)]
        if not all(tips) or len({tip["id"] for tip in tips}) != 1:
            return "未复用同一检查项"
        count = db.execute("SELECT COUNT(*) FROM trials").fetchone()[0]
        return f"{count} 条试用记录"


def _lifecycle():
    with _database() as db:
        origin = _task(db)
        _reject(db, origin)
        states = []
        for passed in (True, True, True, False, False):
            task = _task(db)
            if not learning.prompt_tip(db, task):
                return "检查项过早失效"
            if passed:
                learning.settle_tip(db, task["id"])
            else:
                _reject(db, task)
            states.append(db.execute("SELECT state FROM tips WHERE origin=?", (origin["id"],)).fetchone()[0])
        if learning.prompt_tip(db, _task(db)):
            return "淘汰后仍被召回"
        return " / ".join(states)


def _share(private=False):
    with _database() as db:
        reason = "导入样例须检查空值和空字符串" + ("，参考 sample.csv" if private else "")
        _reject(db, _task(db), reason)
        for _ in range(3):
            task = _task(db)
            if not learning.prompt_tip(db, task):
                return "未建立试用记录"
            learning.settle_tip(db, task["id"])
        results = []
        for line in ("other", "personal"):
            db.execute("UPDATE lines SET share=1 WHERE id=?", (line,))
            results.append("共享" if learning.prompt_tip(db, _task(db, line="other")) else "隔离")
        return " / ".join(results)


CASES = [
    Case("L01", "失败降权只限同线同流程同阶段", "claude / codex / codex / codex", _ranking),
    Case("L02", "历史失败不能覆盖手选执行者", "codex", _manual_choice),
    Case("L03", "关闭学习恢复默认排序并停止注入检查项", "claude 有检查项 / codex 无检查项", _learning_off),
    Case("L04", "同一任务三次召回不重复计样", "1 条试用记录", _reclaim),
    Case("L05", "连续三次通过转正再连续两次返工停用",
         "trial / trial / active / active / retired", _lifecycle),
    Case("L06", "通用检查项需双方开启共享", "隔离 / 共享", _share),
    Case("L07", "双向共享仍过滤含文件名的检查项", "隔离 / 隔离", lambda: _share(private=True)),
]
