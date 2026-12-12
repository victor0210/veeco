# L2「独立验收」阶段失配死循环与节点插话未解阻续跑修复

- **日期**：2026-12-09
- **范围**：`workbench/agents.py`、`workbench/agent_core.py`、`workbench/secretary_graph.py`、`workbench/server.py`、`static/office.js`、`tests/test_p0_p1_shadow_dispatch.py`、`tests/test_bot_hub.py`

## 1. 现象与实库根因

用户反馈任务「智能调度策略看起来还是会有些问题…」在 `01 调研` 节点显示受阻、对节点连续发送「那就设计并且实现一下？」后仍无响应卡住。经查实库 `workbench.sqlite3` 与源码定位到**两处叠加缺陷**：

1. **`agents.py:1359` 遗漏 `独立验收` 导致所有 L2 双步任务必败三次后受阻**：
   - `store.py` 定义 `REVIEW_PHASES = frozenset({"核对原文", "验收", "测试与验收", "独立验收"})`，并在 `finish()` 中对 `is_review` 阶段要求 `result.get("pass") is True`；
   - 但 `agents.py` 硬编码了旧集合 `{"核对原文","验收","测试与验收"}`，遗漏了 L2 双步新增的 `"独立验收"`。导致进入 `独立验收` 时未下发 JSON 验收契约且返回值不含 `"pass"` 字段，被 `store.py` 100% 判为 `rejected` 并触发「验收返工」（即使模型明文输出 `**独立验收通过**` 如任务 `97c720c43acc0a31f21fc062` 同样被误判返工）；连续 3 次后触顶 `max_reject_loops=3` 转为 `status='blocked'`，并把正常回答首段当作受阻原因展示。
2. **`agent_core.py` 节点插话仅写 `note` 事件且不解阻/不唤醒**：
   - 用户盯着受阻节点 `调研` 发送插话后，`run_local_deterministic_turn` 的 `focus_kind == "node"` 分支仅向 `events` 写入 `kind='note'`（执行器提示词仅读取 `kind='material'`），既未将 `blocked`/`waiting`/`failed`/`paused` 任务重置入队，也未更新节点/事项状态与唤醒后台 Worker，却直接回复「已注入并将流式刷新」，导致界面彻底停滞。
   - 同时 `secretary_graph.control_node` 的 `resume`/`retry`/`unblock` 分支未清理 `lease`/`tries`/`wake` 与旧 `task_question:`/`takeover:` 元数据，且未写 `resume` 事件重置驳回计数。

## 2. 修复方案

1. `workbench/agents.py`：新增 `is_review_job(job)` 直接复用 `store.REVIEW_PHASES` 作为单一真源；同步补齐 `static/office.js` 的同类评审阶段列表。
2. `workbench/agent_core.py`：节点插话统一写入 `kind='material'` 使执行器可读；当关联任务处于 `blocked`/`waiting`/`failed`/`paused` 时自动清理过期 `task_question:`/`takeover:` 标记、记录 `resume` 事件、重置 `status='queued', lease='', tries=0, wake=0, reason=''` 并同步刷新 `bot_task_nodes` 与 `bot_matters` 为 `running`；当关联任务已 `done` 时调用 `continue_task` 发起续做回合。
3. `workbench/secretary_graph.py`：`control_node` 在 `resume`/`retry`/`unblock` 时补齐 `lease`/`tries`/`wake` 清零、清理 `task_question:`/`takeover:` 元数据并写入 `resume` 事件。
4. `workbench/server.py`：`/api/agent/chat` 在 `focused_context.focus_kind == "node"` 返回后主动调用 `wake_workers()` 立即唤醒后台执行。

## 3. 验证与重启

- 离线单测：`tests.test_p0_p1_shadow_dispatch`、`tests.test_bot_hub`、`tests.test_secretary_v4`、`tests.test_agent_core`（41/41 通过）及 `bash scripts/verify.sh --ci`。
- 常驻服务：因当前在 Veeco 托管任务内执行，按 `VEECO-OPS-004` 通过脱离父进程的后台延迟脚本触发 `launchctl kickstart -k` 重载 `local.apliot.server`。
