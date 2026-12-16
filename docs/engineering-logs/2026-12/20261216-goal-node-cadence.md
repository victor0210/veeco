# 2026-12-16 · 专项单任务周期、按批执行与跨批去重台账（M-F / M-G 设计）

- **适用版本 / 分支**：`0.6.0` · `feat/goal-canvas-v0.6.0`
- **涉及模块**：`workbench/goal_runs.py`（新增）、`workbench/goal_canvas.py`、`workbench/goals_plans.py`、`workbench/goal_design_review.py`、`workbench/goal_journey.py`、`workbench/goal_progress.py`、`workbench/goal_evaluator.py`、`workbench/goal_repeat.py`、`workbench/agents.py`、`workbench/schedules.py`、`workbench/store.py`、`workbench/server.py`、`static/goal_canvas.js`、`static/goal_chat.js`、`static/bot_goals.js`

## 1. 背景与目标

现有专项画布仅支持「整图单次执行（每个节点对应 1 个 `task_id`）」与「整图每周重复（`goal_repeat`）」，且调度器要求所有直接前置全部 `done`。在 VMEG Lookalike 10 万 leads 实战草稿中，这导致三种真实业务时间口径无法落地：

1. **随到随记 / 按批推进（`batch`）**：上游交付第 1 批明细，下游可立即回收并按批对账，不必等所有批次结束。
2. **每日汇总窗口（`window`）**：每天固定时点按截至当时的已到件出日结，缺件如实列缺口，不等待未到批次。
3. **同批结算 / 终态总账（`once`）**：总账等批次上游全部关闭后再一次按人去重核对，冲回/退信单独触发复核提醒而不静默改写已验收结论。

同时，本地核对原有的「前 12 轮 CSV」历史排重在多批次、跨十万级样本下不足以支撑累计去重，需要专项级加盐哈希去重台账（M-G）。

## 2. 数据模型（增量向后兼容，遵守 `VEECO-COLLAB-003`）

### 2.1 Milestone 可选 `cadence` 与 `scale_json` 字段

```json
{"mode": "once"}
{"mode": "batch"}
{"mode": "window", "every": "day", "at": "18:00"}
```

- 缺省等价于 `{"mode": "once"}`，既有专项行为完全不变。
- `window` 仅支持 `every: "day"`，最小粒度为天，`at` 为 `HH:MM`（用户本地时区）。
- 非 `once` 节点的 milestone JSON **不写入** `task_id`；`milestone["status"]` 改为聚合态：
  - `pending`：尚未产生任何 run；
  - `running`：存在活跃 run 且节点未关闭；若最新 attempt 中存在 `blocked` 且无 `running` 则聚合为 `blocked`；
  - `done`：节点已满足关闭条件（`closed=True` 且所有有效 run 完成）。
- `goal_canvas.locked(node)` 同步把「节点在 `goal_node_runs` 中存在任何记录」视为 `locked`。
- `goal_specs` 增量列（`ensure_schema_columns`）：`scale_json TEXT NOT NULL DEFAULT '{}'`。
- **兼容性保护**：仅当 `cadence.mode != "once"` 时纳入设计复核/试跑指纹摘要，保留所有历史 `once` 草稿与试跑记录的原有指纹。

### 2.2 新增表（`workbench/goal_runs.py` `SCHEMA`，合入 `goals_plans.SCHEMA`）

```sql
CREATE TABLE IF NOT EXISTS goal_node_runs(
  goal TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
  line TEXT NOT NULL,
  node TEXT NOT NULL,
  run_key TEXT NOT NULL,
  attempt INTEGER NOT NULL,
  task_id TEXT NOT NULL DEFAULT '',
  delegation_id TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL, -- pending | running | done | blocked | stale | skipped
  amount INTEGER,
  label TEXT NOT NULL DEFAULT '',
  excerpt TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '',
  created INTEGER NOT NULL,
  updated INTEGER NOT NULL,
  PRIMARY KEY(goal, node, run_key, attempt)
);
CREATE INDEX IF NOT EXISTS goal_node_runs_status ON goal_node_runs(goal, node, status);
CREATE UNIQUE INDEX IF NOT EXISTS goal_node_runs_task ON goal_node_runs(task_id) WHERE task_id != '';

CREATE TABLE IF NOT EXISTS goal_identity_index(
  goal TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
  line TEXT NOT NULL,
  key_hash TEXT NOT NULL,
  first_node TEXT NOT NULL,
  first_run TEXT NOT NULL,
  status TEXT NOT NULL,
  created INTEGER NOT NULL,
  PRIMARY KEY(goal, key_hash)
);
```

- 同一 `(goal, node, run_key)` 只认 `MAX(attempt)` 为当前有效尝试；历史 attempt 保留审计。
- `goal_identity_index` 只存 `SHA-256(f"{salt}:c:{addr}")` / `SHA-256(f"{salt}:i:{key}")`（带 `c:`/`i:` 命名空间防碰撞），盐存 `meta` 键 `goal_id_salt:<gid>`（在 `launch_goal` / `ensure_default_goal_spec` / `finalize` 写入，并在 `ensure_schema_columns` 为历史专项补齐，随专项删除清理，不入 Git、不存原文）。

## 3. 边语义与运行规则（不新增边字段，由消费者 `cadence` 推导）

| 消费者 | 前置允许类型 | 就绪 / 触发规则 | 关闭条件（节点变为 `done`） |
| --- | --- | --- | --- |
| `once` | `once` / `batch` / `window` | 所有直接前置 `status == "done"`（即已关闭） | 单次任务/本人确认/委派完成 |
| `batch` | `once` / `batch`（**禁止 `window` 前置**，`check_graph` 报错拦截） | ① 所有 `once` 前置 `done`；② 无 `batch` 前置时为「批次来源」，由用户在节点手动「新增一批」触发；有 `batch` 前置时，**有效 `run_key` 为所有直接 `batch` 前置当前有效 `done`（非 `stale`）`run_key` 的交集**，避免多分支合流在部分批次上死锁；③ `me`/`external` 节点在就绪时于 `goal_node_runs` 物化 `status='pending'` 记录（`external` 同时生成带 `run_key` 的委派待审批卡） | ① 来源节点：用户点「不再新增批次」（`source_closed=True`）且全部已建 `run_key` 均 `done`（0 批关闭亦合法）；② 消费节点：所有直接前置 `done` 且每个交集 `run_key` 均有本节点当前有效 `done` run；按拓扑序级联关闭 |
| `window` | `once` / `batch` / `window` | ① 所有 `once` 前置 `done`；② `schedules.py` 周期循环到 `at` 且 `today_at_ts >= activated_ts`（本地时间当天未跑过 `YYYY-MM-DD`）时生成当日 run（亦支持手动 `trigger_window` 立即执行当日/收尾窗口），读取截至此刻上游已交付的 `done` run，缺件如实列出，**不等待** | 所有直接前置均 `done` 且无 `pending`/`running` 窗口 run 时，自动或显式触发一次收尾窗口（若当日定期窗口已先跑完，则用 `YYYY-MM-DD#final`）且该收尾窗口 `done` 后关闭 |

### 3.1 冲回与更正（`redo`）

1. 用户在节点某 `run_key = k` 点「重做」（必填 `reason`）→ 若节点或来源已关闭则重开为 `running`，生成 `attempt + 1`；若原 attempt 关联了尚未 `done` 的任务则将其暂停（理由 `"批次已冲回/作废"`）并返回 `cancel_ids`（供 `server.py` 终止活跃子进程）。
2. 所有直接/传递依赖的下游 `batch` 节点若存在 `run_key = k` 的当前有效 run，将其标为 `status='stale'`（未 `done` 的关联任务同样暂停并加入 `cancel_ids`）；`sync_from_task` 拒绝接受 `stale` 或非 `MAX(attempt)` 的回传；待上游 `k` 新 attempt `done` 后，下游自动创建 `attempt + 1` 并重新派发。
3. 下游 `once` 节点（如总账 M8）：
   - 若尚未开始/未 `done`：等待上游重新关闭后自然执行；
   - 若已 `done`：生成待审批条目 `kind="review_rework"`（保留 `run_key`/`run_label`/`attempt`，允许在 `canvas=1` 与 `canvas=0` 下通过 `handle_goal_approval` 确认重开节点或人工签收留痕），**绝不自动改写已验收结论**；同时若专项处于 `review` 且存在无效化验收前提，退回 `active` 并清空过期 `outcome_eval_json`。

### 3.2 安全边界与限额

- **整图周期互斥**：`goal_repeat._template()` 检查若存在任意 `cadence.mode != "once"` 的节点，直接抛 `Problem("单节点按批/按日运行时请勿同时启用整图周期")`。
- **并发与总量限额**：单节点并发活跃（`pending`/`running`）run ≤ 5；单专项 `goal_node_runs` 总行数 ≤ 2000（超出抛 `Problem` 提示归档旧批）；`window` 最小粒度为天。
- **人工与外部风险门**：`owner_type` 为 `me` 或 `external`（及 `risk == "external"`）时，每个 run 独立走现有人工确认 / 委派 / 待审批卡片，文案附带 `[run_key / label]`，上一批确认绝不自动放行下一批。
- **暂停、任务映射与状态聚合完整闭环**：
  - `extra_tasks`（`goals_plans.py`）排除所有已登记在 `goal_node_runs` 中的 `task_id`，防止非 `once` 批次任务被误显示为幽灵节点；
  - `store.py` 派发队列与 `goal_canvas.hold_phase` 同时检查 `milestone.task_id` 与 `goal_node_runs` 活跃 `task_id`；
  - `agents.py` 与 `goal_action("complete")` 的未完成任务检查排除已 `stale`/被替代的 `goal_node_runs` 任务；
  - `goal_progress.worker_contract` / `attach` 按 `task_id` 反查 `goal_node_runs`，并在进度键中加入 `(run_key, attempt)`；
  - `on_goal_task_finished` / `on_goal_task_verified` / `on_goal_task_blocked` / `on_goal_delegation_updated` 先按 `task_id` / `delegation_id` 查 `goal_node_runs`，且 `on_goal_task_verified` 在 `if spec.get("canvas"): return` 之前完成 run 同步与推进；
  - `update_goal_node` 将 `add_batch` / `close_source` / `redo_run` / `trigger_window` / `run_key` 人工确认分支出单次 `once` 节点的 `ready` 锁检查，仍受 `spec["status"]` 与 `canvas_holds_json` 约束；
  - `schedules.py` 在每轮 `tick_windows`（按 `(goal, node)` 包裹在 `SAVEPOINT` 中保证隔离）触发后调用 `wake_workers()`；
  - `list_enriched_goals` 对 `goal_node_runs` 做单次批量聚合查询，避免 `/api/state` N+1 查询；完整 attempt 历史只在 `get_goal_detail` 返回。

### 3.3 大规模跨批去重台账（M-G）

- 本地核对（`goal_journey`）默认只读核对，**仅当显式传入 `commit_ledger=True` 时**才把本批已执行/已排除主体写入 `goal_identity_index`（未确认试跑绝不污染后续正式批次）。
- 单批 CSV 仍受 8 MB / 10 万行限制；查询时按分批 `IN (...)` 过滤 `WHERE goal=? AND line=? AND key_hash IN (...)`（不把 100 万行全量拉进内存）；写入前校验 `existing + new_unique <= 1_000_000`（超出抛 `Problem` 提示不静默截断）；遇到后续退订/排除时通过 `ON CONFLICT DO UPDATE SET status='excluded' WHERE excluded.status='excluded'` 升级状态；同批次重验时排除 `first_run == current_run_key`。
- 本地核对报告新增 `prior_batch_duplicates`（「与此前批次重复 N」），`history_key` 纳入台账 `(count, max(rowid))`；严格按 `(goal, line)` 隔离。

## 4. 关键接入点清单

- `workbench/goal_runs.py`：Schema、run 生命周期（`create_batch_run` / `close_source` / `redo_run` / `trigger_window` / `sync_from_task` / `tick_windows` / `summary_for_goal` / `batch_summaries_for_goals`）、`goal_identity_index` 读写。
- `workbench/goal_canvas.py`：`check_graph`（校验 `cadence`、`window` 不得前置 `batch`）、`locked`、`ready`、`dispatch_inputs` / `direct_inputs`（传入 run 上游交付与缺口）、`hold_phase`、`attach_status`、`unverified`（保留 `definition_basis`）。
- `workbench/goals_plans.py`：`_normalize_criteria_list`（`definition_basis`）、`_normalize_milestones_list`（`cadence`、`source_closed`）、`_normalize_approvals_list`（`review_rework` 与 `run_key`/`run_label`/`attempt`）、`_planning_tasks`（保留 `cadence`）、`extra_tasks` 排除 run 任务、`_dispatch_milestone_task`、`_advance_goal_after_node_done`（物化 `me`/`external` pending run）、`on_goal_*` 全套回调、`handle_goal_approval`（`review_rework` 与 per-run 委派）、`update_goal_node`、进度与告警、批号盐生命周期、`list_enriched_goals` / `get_goal_detail`（输出 `runs` 摘要，默认 `[]`）。
- `workbench/schedules.py`：周期循环调用 `goal_runs.tick_windows(db, cur_ts)` 并在有触发时 `wake_workers()`。
- `workbench/store.py` & `workbench/goal_progress.py` & `workbench/goal_evaluator.py` & `workbench/agents.py`：held phase 拦截、per-run 进度契约、`_check_canvas_review` 兼容 `skipped`/非启用、排除 `stale` 任务。
- `workbench/goal_journey.py`：`WORKFLOW_POLICY`（移除旧 "never invent streaming"，补充 `once`/`batch`/`window` 三模式与语义）、`PLAN_FIELDS`（加入可选 `cadence`）、`EXERCISE`（覆盖两批+迟到+窗口部分到件+冲回）；M-G 台账接入 `_table` / `exercise`。
- `workbench/goal_design_review.py` & `workbench/goal_chat.py`：M-A..M-E 逻辑、双向复核检查点修复、预算保护（剩余 `< 12s` 不写入未补测后代到检查点）。
- 前端 `static/goal_canvas.js` / `static/goal_chat.js` / `static/bot_goals.js`：就绪条、验收口径与规模常显、缺前置虚线建议与拓扑序核对、节点徽标（「按批」「每日」）、详情区 run 列表（批次标签、状态、数量、「重做」「新增一批」「不再新增批次」「立即汇总」）。

## 5. 方案 Review Agent 预审采纳记录（2026-12-16）

独立 `方案 Review Agent`（Subagent `01c9069b`）初始裁决为 `MODIFY`（4 条 P0、4 条 P1、3 条 P2、1 条 P3），已全部采纳进上文设计：

| 级别 | 发现 | 采纳修正 |
| --- | --- | --- |
| P0-1 | 非 `once` 缺 `task_id` 导致 `extra_tasks` 产生幽灵节点、进度与待验收断链 | 排除 `goal_node_runs.task_id` 出 `extra_tasks`，`goal_progress` / `attach_status` / `pending_verify` 按 `task_id` 回查 runs 且进度 key 含 `(run_key, attempt)` |
| P0-2 | `_normalize_approvals_list` 与 `handle_goal_approval` 拒收 `review_rework` | 白名单加入 `review_rework` 及 `run_key`/`run_label`/`attempt`，`canvas=1` 放行确认/签收 |
| P0-3 | `on_goal_task_verified` 早退、`on_goal_task_blocked` 漏查、`update_goal_node` 被 `locked` 拦截、`stale` 任务滞留 | 先同步 run 再判自动完结；`blocked` 优先查 runs；run 操作分流 `ready` 锁；`redo`/`stale` 暂停旧任务并返回 `cancel_ids`，`agents.py`/`complete` 排除 `stale` |
| P0-4 | `me`/`external` 消费批无 `pending` run、`delegation` 覆盖节点字段 | 就绪时物化 `pending` run 与 per-run 委派卡，按 `delegation_id`/run 匹配更新；前端 `status()` 识别待处理 run |
| P1-5 | 多上游交并死锁、`window` 激活时间竞态、`tick` 未唤醒 worker | 消费批取有效 `run_key` 交集并拓扑级联关闭；`window` 校验 `today_at_ts >= activated_ts`、仅在无活跃 run 时 `#final`、`SAVEPOINT` + `wake_workers()` |
| P1-6 | 台账盐在只读事务写入、dry-run 污染、哈希碰撞、100 万全表加载 | 盐在写路径生成与清理；`commit_ledger=True` 才写台账；带 `c:`/`i:` 命名空间、分块 `IN` 查询、`excluded` 状态升级 |
| P1-7 | `_planning_tasks`/`unverified` 剥离新字段、M-B 预算中断写入未重测后代、`scale` 防除零 | 保留 `cadence` 与 `definition_basis`；后代移出 `kept` 后若 `< 12s` 不写入检查点；`scale` 防除零且按到汇路径折算 |
| P1-8 | `_check_canvas_review` 与 `redo` 退回状态 | 允许 `skipped` 节点，冲回后 `review` 退回 `active` 并清空过期 `outcome_eval_json` |
| P2-9..11 | `list_enriched_goals` N+1、旧 `once` 指纹保护、弹层拓扑序 | 批量查询 runs；仅 `mode != "once"` 进指纹；启动弹层 `i+1` 改拓扑序 |

## 6. VMEG 实战验证对应关系

| VMEG 环节 | 对应设计 |
| --- | --- |
| M6/M7 人工发布评论 / 发送邮件 | 批次来源或 `batch` 节点（人工/外部每批独立确认，打批号） |
| M9/M10 评论与邮件按批回收 | `batch` 节点：先到先记，同批等待对应 M6/M7 完成 |
| M11/M12 当日截账与日结 | `window` 节点（`every: "day"`）：不等待未到件，按截至时点如实列缺口 |
| M8 按唯一联系人总账对账 | `once` 节点：自动等待 M9/M10 关闭后执行，配合 `goal_identity_index` 跨批去重 |
| 退信 / 撤评冲回 | 对对应批 `redo`：下游重跑新 attempt，M8 若已 `done` 则触发 `review_rework` 人工复核提醒 |
