"""Worker selection, recovery and feedback replays. No worker process is started."""
from functools import partial
from unittest.mock import patch

from workbench import composer_models, learning, line_routing, store
from workbench.server import mutate

from .learning import _database
from .model import Case

CASES = []
POOL = {"codex", "claude"}
NOW = 1_800_000_000


def _isolated(run, *args):
    with _database() as db, patch.object(store, "now", return_value=NOW):
        return run(db, *args)


def _add(name, expected, run, *args):
    CASES.append(Case(f"E{len(CASES)+1:02}", name, expected, partial(_isolated, run, *args)))


def _confirm(db, cid):
    version = db.execute("SELECT version FROM candidates WHERE id=?", (cid,)).fetchone()[0]
    store.confirm(db, [{"id": cid, "version": version}])


def _task(db, agent="codex", flow="quick"):
    cid = store.create_candidate(db, dict(line="personal", title="核查导入数据的空值处理", flow=flow, agent=agent))
    _confirm(db, cid)
    return cid


def _state(db, cid):
    return store.one(db, "SELECT * FROM tasks WHERE id=?", (cid,))


def _act(db, cid, action, **params):
    store.task_action(db, cid, action, {"revision": _state(db, cid)["revision"], **params})


def _model(db, inherit, change):
    def default(line, name, agent="codex"):
        rule = {"agent": agent, "params": {"model": name}} if name else None
        composer_models.save_project(db, line, "execute", rule)

    default("personal", "alpha")
    default("other", "bravo", "claude" if change == "异引擎改派" else "codex")
    cid = mutate(db, "/api/candidate", {
        "line": "personal", "title": "核查导入", "flow": "quick", "agent": "codex",
        "model_params": {"model": "manual"}, "inherit_project_exec": inherit,
        "remember_selection": False, "request_id": "replay",
    })["id"]
    if change == "草案改派":
        line_routing.reassign_task_line(db, cid, "other", record_learning=False)
    _confirm(db, cid)
    if change in ("更换默认", "取消默认"):
        default("personal", "new" if change == "更换默认" else None)
    if change in ("受阻改派", "受阻重试"):
        store.finish(db, store.claim(db, POOL), error="model_not_found")
        if _state(db, cid)["status"] != "blocked":
            return "永久错误仍重试"
    if change == "暂停改派":
        _act(db, cid, "pause")
    if change == "手动切换后改派":
        _act(db, cid, "config", agent="codex", model_params={"model": "changed"})
    if change.endswith("改派") and change != "草案改派":
        line_routing.reassign_task_line(db, cid, "other", record_learning=False)
    if change in ("受阻改派", "受阻重试", "暂停改派"):
        _act(db, cid, "resume")
    job = store.claim(db, POOL)
    if not job or job["id"] != cid or job["line"] != ("other" if change.endswith("改派") else "personal"):
        return "任务归属错误或无法领取"
    return f"{job['runner']} / {job['model_params'].get('model')}"


for change, inherited, explicit in (
    ("更换默认", "alpha", "manual"), ("取消默认", "alpha", "manual"),
    ("草案改派", "bravo", "manual"), ("暂停改派", "bravo", "manual"),
    ("受阻改派", "bravo", "manual"), ("异引擎改派", "alpha", "manual"),
    ("受阻重试", "alpha", "manual"), ("手动切换后改派", "changed", "changed"),
):
    _add("继承模型后" + change, "codex / " + inherited, _model, True, change)
    _add("手选模型后" + change, "codex / " + explicit, _model, False, change)


def _pool(db, agent, pool, line, remote, flow):
    tid = _task(db, agent, flow)
    job = store.claim(db, set(pool), line=line, remote=remote)
    if job:
        return job["runner"]
    state = _state(db, tid)
    if state["status"] != "queued" or state["tries"] or state["lease"]:
        return "未执行却消耗次数或占用租约"
    if not line and not remote and agent != "auto":
        job = store.claim(db, POOL)
        return "补齐后由 " + job["runner"] if job else "补齐后仍不可领"
    return "保留队列"


for title, agent, pool, line, remote, flow, expected in (
    ("手选 Codex 缺失，不得转给 Claude", "codex", ["claude"], None, False, "quick", "补齐后由 codex"),
    ("手选 Claude 遇空池，恢复后仍选原引擎", "claude", [], None, False, "brief", "补齐后由 claude"),
    ("自动分配只有 Claude 可用", "auto", ["claude"], None, False, "brief", "claude"),
    ("自动分配无可用执行者", "auto", [], None, False, "quick", "保留队列"),
    ("只提供本地归档能力不代跑普通任务", "auto", ["local"], None, False, "brief", "保留队列"),
    ("归档任务即使指定云端引擎也只走本地", "codex", ["codex", "local"], None, False, "archive", "local"),
    ("相同执行者不能从另一项目领走任务", "codex", ["codex"], "other", False, "quick", "保留队列"),
    ("远端领取不能抢占本机 Codex", "codex", ["codex"], None, True, "brief", "保留队列"),
):
    _add(title, expected, _pool, agent, pool, line, remote, flow)


def _conflict(db, action):
    tid = _task(db)
    before = _state(db, tid)
    if action == "confirm":
        _confirm(db, tid)
        return f"{db.execute('SELECT COUNT(*) FROM tasks').fetchone()[0]} 个任务"
    _act(db, tid, "pause")
    paused = _state(db, tid)
    try:
        if action == "stale":
            store.confirm(db, [{"id": tid, "version": 0}])
        else:
            store.task_action(db, tid, action, dict(revision=before["revision"], priority=2,
                                                    agent="claude", wake=NOW+60))
    except store.Problem as exc:
        agent = db.execute("SELECT agent FROM candidates WHERE id=?", (tid,)).fetchone()[0]
        if _state(db, tid) == paused and agent == "codex":
            return f"{exc.status} 保留暂停"
        return "拒绝后状态仍变化"
    return "旧版本被接受"


_add("重复确认同一候选", "1 个任务", _conflict, "confirm")
for action, label in (("stale", "确认旧候选"), ("resume", "恢复"), ("pause", "重复暂停"), ("stop", "停止"),
                      ("config", "换引擎"), ("wait", "设置等待"), ("priority", "调整优先级")):
    _add("另一端暂停后用旧版本" + label, "409 保留暂停", _conflict, action)


def _fencing(db, cause, error):
    tid = _task(db)
    old = store.claim(db, POOL)
    if cause in ("暂停", "停止", "等待", "恢复重领"):
        action = {"暂停": "pause", "停止": "stop", "等待": "wait", "恢复重领": "pause"}[cause]
        _act(db, tid, action, wake=NOW+60)
        if cause == "恢复重领":
            _act(db, tid, "resume")
    elif cause == "重启重领":
        store.recover_orphaned_leases(db)
    else:
        db.execute("UPDATE tasks SET expires=? WHERE id=?", (NOW, tid))
    if cause.endswith("重领"):
        new = store.claim(db, POOL)
        if not new or new["lease"] == old["lease"]:
            return "没有新租约"

    def snapshot():
        counts = tuple(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                       for table in ("steps", "deliveries", "observations", "events"))
        counters = db.execute("SELECT busy_count,lost_count FROM task_recovery WHERE task=?", (tid,)).fetchone()
        return _state(db, tid), counts, counters

    before = snapshot()
    try:
        store.finish(db, old, result={"output": "迟到的结果"}, error=error)
    except store.Problem as exc:
        if snapshot() != before:
            return "旧结果产生副作用"
        return f"{exc.status} 拒绝"
    return "错误接受旧结果"


for interruption in ("暂停", "停止", "等待", "到期", "到期重领", "重启重领", "恢复重领"):
    for error, label in ((None, "成功结果"), ("database is locked", "写锁错误")):
        _add(interruption + "后旧执行者回传" + label, "409 拒绝", _fencing, interruption, error)


def _recovery(db, events):
    tid = _task(db)
    for event in events:
        db.execute("UPDATE tasks SET wake=0 WHERE id=?", (tid,))
        job = store.claim(db, POOL)
        if not job:
            return "过早停靠"
        if event == "失联":
            db.execute("UPDATE tasks SET expires=? WHERE id=?", (NOW, tid))
            store.claim(db, set())
        elif event == "重启":
            store.recover_orphaned_leases(db)
        else:
            store.finish(db, job, error={"写锁": "SQLITE_BUSY_SNAPSHOT", "超时": "connection timeout",
                                         "限流": "HTTP 429", "权限": "permission denied: database is locked",
                                         "模型": "model_not_found: retry after timeout"}[event])
    state = _state(db, tid)
    if state["lease"] or state["status"] not in ("queued", "blocked"):
        return "未释放执行权"
    counters = db.execute("SELECT busy_count,lost_count FROM task_recovery WHERE task=?", (tid,)).fetchone()
    busy, lost = counters or (0, 0)
    failures = db.execute("SELECT COUNT(*) FROM observations WHERE ok=0").fetchone()[0]
    if failures != state["tries"]:
        return "历史扣分次数与失败数不同"
    if state["status"] == "blocked":
        status = "停靠" if not state["wake"] else "停靠仍有唤醒"
    elif state["wake"]:
        if store.claim(db, POOL):
            return "退避期间提前领取"
        status = f"退避{state['wake']-NOW}秒"
    else:
        status = "排队"
    return f"{status} 锁{busy} 失联{lost} 失败{failures}"


# Freeze random jitter, not scheduling decisions or the database clock transitions.
def _retry(db, events):
    with patch.object(store.secrets, "randbelow", return_value=0):
        return _recovery(db, events)


for events, expected in (
    ("超时", "退避4秒 锁0 失联0 失败1"), ("限流", "退避10秒 锁0 失联0 失败1"),
    ("超时 限流", "退避20秒 锁0 失联0 失败2"), ("限流 超时 超时", "停靠 锁0 失联0 失败3"),
    ("权限", "停靠 锁0 失联0 失败1"), ("模型", "停靠 锁0 失联0 失败1"),
    ("写锁", "退避4秒 锁1 失联0 失败0"), ("写锁 " * 5, "退避60秒 锁5 失联0 失败0"),
    ("写锁 " * 6, "停靠 锁6 失联0 失败0"), ("失联 失联", "排队 锁0 失联2 失败0"),
    ("失联 重启 失联 失联", "停靠 锁0 失联3 失败0"), ("重启 重启", "排队 锁0 失联0 失败0"),
    ("超时 写锁", "退避4秒 锁1 失联0 失败1"), ("写锁 重启 失联", "排队 锁1 失联1 失败0"),
    ("写锁 失联 限流", "退避10秒 锁1 失联1 失败1"), ("失联 权限", "停靠 锁0 失联1 失败1"),
):
    _add("恢复序列 " + events.strip(), expected, _retry, events.split())


def _correction(db, operation):
    topic = "核对导入样例的空值处理"
    cid = store.create_candidate(db, {"line": "personal", "title": topic})
    line_routing.reassign_task_line(db, cid, "other", record_learning=operation != "仅本次改派")
    if operation == "重复改派":
        line_routing.reassign_task_line(db, cid, "other")
    rules = line_routing.list_routing_corrections(db)
    if operation in ("重复改派", "仅本次改派"):
        line = db.execute("SELECT line FROM candidates WHERE id=?", (cid,)).fetchone()[0]
        return f"{line} / {len(rules)} 条纠偏"
    rule, = rules
    key, terms = rule["id"], rule["editable_terms"]
    if operation == "重复撤销":
        first = line_routing.delete_routing_correction(db, key)
        second = line_routing.delete_routing_correction(db, key)
        if not first["deleted"] or second["deleted"]:
            return "撤销次数错误"
        return f"{len(line_routing.list_routing_corrections(db))} 条纠偏"
    if operation == "旧版本覆盖":
        line_routing.update_routing_correction(db, key, to_line="other", terms=terms[:1], revision=rule["revision"])
    snapshot = line_routing.list_routing_corrections(db)
    edit = {"清空关键词": [], "新增陌生关键词": terms + ["未授权的词"]}.get(operation, terms)
    try:
        line_routing.update_routing_correction(
            db, key, to_line="" if operation == "目标为空" else "other", terms=edit, revision=rule["revision"])
    except store.Problem as exc:
        if snapshot != line_routing.list_routing_corrections(db):
            return "错误更新仍改变规则"
        return f"{exc.status} 保留原规则"
    return "错误接受修改"


for op, expected in (
    ("重复改派", "other / 1 条纠偏"), ("仅本次改派", "other / 0 条纠偏"), ("重复撤销", "0 条纠偏"),
    ("旧版本覆盖", "409 保留原规则"), ("清空关键词", "400 保留原规则"),
    ("新增陌生关键词", "400 保留原规则"), ("目标为空", "400 保留原规则"),
):
    _add("草案纠偏 " + op, expected, _correction, op)


def _tip(db, outcomes, age):
    origin = _task(db)
    advice = "导入样例须覆盖空值和空字符串"
    store.event(db, origin, "rejected", advice)
    learning.settle_tip(db, origin)
    for outcome in outcomes:
        tid = _task(db)
        task = store.one(db, "SELECT * FROM candidates WHERE id=?", (tid,))
        if not learning.prompt_tip(db, task):
            return "经验过早停用"
        if outcome == "退":
            store.event(db, tid, "rejected", advice)
        learning.settle_tip(db, tid)
    if age:
        db.execute("UPDATE tips SET created=?", (learning.now() - age * 86400,))
    next_id = _task(db)
    next_task = store.one(db, "SELECT * FROM candidates WHERE id=?", (next_id,))
    tip = learning.prompt_tip(db, next_task)
    states = db.execute("SELECT state FROM tips").fetchall()
    if len(states) != 1:
        return "重复提炼同一经验"
    state = {"trial": "试用", "active": "转正", "retired": "停用"}[states[0][0]]
    return state + (" / 召回" if tip else " / 不召回")


for sequence, age, expected in (
    ("过过", 0, "试用 / 召回"), ("过退过过", 0, "试用 / 召回"),
    ("退过过过", 0, "转正 / 召回"), ("退过退", 0, "试用 / 召回"),
    ("退退", 0, "停用 / 不召回"), ("过过过退", 0, "转正 / 召回"),
    ("", 44, "试用 / 召回"), ("", 46, "停用 / 不召回"),
):
    label = f"无评估 {age} 天" if age else "验收序列 " + sequence
    _add("经验" + label, expected, _tip, sequence, age)
