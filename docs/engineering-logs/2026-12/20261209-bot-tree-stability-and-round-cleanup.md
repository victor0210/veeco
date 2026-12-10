# 2026-12-09 Veeco Bot 左侧树防抖、稳定排序与移除误拆轮次节点

## 背景与根因

1. **展开抖动与高度跳变**：`.bot-matter-wrap.is-expanded` 在展开态临时叠加 `margin: 4px 0; padding: 2px 0 4px;` 及边框卡片壳，导致父行点击展开/收起时相对上方元素产生 `6px` 纵向位移；同时 `static/views.js` 的 `savedScrolls` 遗漏 `.bot-v4-list-scroll` 与 `.bot-v4-stream-scroll`，重渲染时滚动条归零。
2. **「Agent 执行中」动态跳位与混排**：`bot_matters` 默认按 `updated_at DESC` 排序且 `ensure_matter_thread()` 点击事项时会刷新 `updated_at`，导致多任务树与单任务穿插并在心跳/步骤更新时互相抢位。
3. **「第 5~8 轮」语义模糊与跨阶段漂移（任务拆解投影缺陷）**：`secretary_graph._build_task_auto_graph()` 此前在 `sidx == t_stage` 且 `task_turn_changes >= 2` 时，直接把无阶段归属的历史会话轮次（`turn_rows[-4:]`）展开为当前活跃阶段的子节点；当轮次改动仅含被过滤噪声文件（`.pnpm-store/`、`.agents/`、证据截图）时回退为无语义的 `第 N 轮`，且一旦任务从 `03 研发` 推进到 `04 测试与验收`，同一批 `第 5~8 轮` 会整体漂移到 `04 测试与验收`。

## 关键改动

- **移除误拆轮次节点**（`workbench/secretary_graph.py`）：`build` / `research` 等多阶段流水线在无显式子任务源（`collab.task_links` / `task_todolist` / `task_plans` / `work_track_items`）时，严格按真实阶段输出 1 阶段 1 节点（如 `01 调研 → 02 设计 → 03 研发 → 04 测试与验收`），不再把 `task_turn_changes` 轮次计数器拼装为伪子任务节点；代码改动统计继续归属到右侧节点实时流 `diff_summary` 与活跃阶段摘要中。
- **左栏零抖动展开与稳定排布**（`static/app.css`、`static/bot.js`、`static/views.js`、`workbench/secretary_prep.py`）：
  - `.bot-matter-wrap.is-expanded` 改为无卡片零几何增量（`margin: 0; padding: 0;`），`.bot-tree-stage-row` 与 `.bot-tree-child` 右内边距统一为 `8px`，全列右侧状态/计数与顶层行像素对齐（误差 `<= 1px`）；
  - 切换选中下方事项或阶段节点时冻结上方已展开事项/阶段（`_freezeExpandedMatterBeforeSwitch` / `_freezeExpandedStageBeforeNodeSwitch`），不再静默折叠上方树导致被点击行向上跳位（原实测跳变 `104.25px` → `0.0px`）；
  - `savedScrolls` 纳入 `.bot-v4-list-scroll` 与 `.bot-v4-stream-scroll`，避免重渲染滚动归零；
  - `ensure_matter_thread()` 不再改写 `bot_matters.updated_at`；`build_workspace()` 的 `tracking` 分组采用稳定排序（`Agent 执行中` 为多阶段/多任务树优先、单任务在后，同层按不可变 `created_at DESC, id ASC` 固定顺位）。

## 验证结果

- `PYTHONPATH=. python3 -m unittest tests.test_secretary_v4 -v`：11/11 通过（含无伪 `第 N 轮` 节点、阶段推进不漂移与 `tracking/running` 稳定顺位断言）。
- `PYTHONPATH=. python3 tests/verify_bot_ui.py`：全量 Playwright E2E + 亮/暗/移动端 `390×844` 真图复核通过（新增事项级与阶段级展开/收起 `<= 0.5px` 零位移断言）。
- `bash scripts/verify.sh --ci`：全仓语法、CSP/白名单与单测门禁通过。
