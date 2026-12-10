# 2026-12-09 · 右侧任务列表精简 Hover 卡片与阶段感知协同合并 DAG 集成

- **右侧任务列表去噪 + Agent 风格 Hover 详情卡**：
  - 彻底移除右侧任务列表行内的 `L0–L3` 层级徽标与项目路径副行（`bot-row-proj`），仅保留任务标题与简洁进度计数（如 `2/7`、`2/3`）。
  - 复用 Agent 工作台同源的 `#apPreviewCard`（`data-tip-card="1" data-tip-pos="left"`），悬停任务行时在左侧贴边展示完整标题、项目与路径、更新时间、当前阶段进展及协同分支汇总（如 `含 3 项研发中段补改/无冲突并行分支`）。
- **拒绝暴力尾端排队：按「主任务阶段 × 文件写冲突概率」五态智能整合**：
  - `workbench/collab.py` 新增 `classify_task_stage()` 与显式无交集文件低冲突判别（`explicit_disjoint_files`），并修复 `upsert_context_card()` 刷新时误覆盖已有 `touched_files_json` 的问题：
    1. **前置协同汇入（`co_design`）**：主任务尚未写代码（排队 / 调研 / 设计）且高相关 -> 提前汇入下一规划/设计/研发阶段，合并成同一轮设计实现；
    2. **研发中段插话（`mid_exec`）**：主任务正在写代码（研发 / 草稿）且同文件或未分文件高相关 -> 挂入当前研发阶段队列，`workbench/store.py` 在「研发 → 验收」边界触发最多 1 次增量补改，改完再统一进入验收；
    3. **验收后续跑（`tail_followup`）**：主任务已进入测试与验收/发布阶段且高冲突 -> 不打断验收，安全留队列等待验收通过后自动续跑下一轮；
    4. **无冲突并行分支（`parallel_branch`）**：主任务已在研发/验收、同主题但显式改动不同文件且非串行仓（`conflict_score < 0.40`） -> 不排队阻塞，独立并行推进与自验收，并通过 `task_collab_parent` 挂入同一主事项；
    5. **冲突串行接续（`sequence_wait`）**：不同任务或显式另开任务撞同一活跃文件或串行仓 -> 独立建任务保持隔离上下文，`waiting (dep:<主任务>)` 自动等待前置释放后唤醒，相关时同步挂入主事项尾端。
- **全生命周期持久化与 Bot 关系图/右侧树统一视图**：
  - `workbench/task_queue.py` 新增 `task_merged_items:<tid>`（复用 `meta` 表，符合 `VEECO-COLLAB-003` 零破坏向后兼容）与 `pop_selected_queued()`，完整追踪并入需求的 `waiting → running → done` 状态，避免出队后在关系图中消失。
  - `workbench/secretary_graph.py` 与 `workbench/secretary_prep.py` 在保留主任务多阶段流水线（`01 调研 → 02 设计 → 03 研发 → 04 测试与验收`）的前提下，将 5 类协同/并入节点按语义挂载到对应阶段列或尾端续跑列，并抑制已嵌套子任务在右侧栏重复建卡。
  - `static/bot_graph.js`、`static/bot.js`、`static/app.js`、`static/app.css` 落地 `协同 / 补改 / 续跑 / 并行 / 接续` 克制标签、虚线协同卡片与 `context_ref` 点线连线、节点详情页 `.bot-node-collab-banner` 路由说明条，以及点击 Bot 对话卡片直达主事项对应子节点。
- **验证记录**：
  - 单元测试：`tests/test_silent_auto_merge.py`（8/8，新增五态路由与 DAG 投影全流程用例）、`tests/test_wave1_usage_queue_handoff.py`（8/8）、`tests/test_secretary_v4.py`（12/12）、`tests/test_bot_hub.py`（7/7）、`tests/test_artifacts_and_collab.py` + `tests/test_collab_governance.py`（19/19），合计 54/54 全部通过。
  - Playwright 视觉与交互回归：`tests/verify_bot_panel_ux_ui.py`、`tests/verify_bot_collab_dag_ui.py`、`tests/verify_bot_ui.py`、`tests/verify_silent_collab_ui.py`，并完成真图 `bot-rail-hover-preview.png` 与 `bot-collab-dag-preview.png` 自检。
