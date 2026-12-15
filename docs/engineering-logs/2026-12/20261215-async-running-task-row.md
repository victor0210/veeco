# 2026-12-15 · 优化右侧任务面板异步监控与执行中主/子任务共存展示

适用分支 `feat/veeco-v0.5.3`。涉及 `static/app.js`、`static/bot.js`、`static/app.css` 与 `tests/verify_task_background_ui.py`。

## 原因与改动

当右侧任务面板 `#botTaskPanel` 中同一任务同时挂载异步后台监控（`background_activity` / `background_reports`）与前景执行中主任务或阶段子任务树时，存在树线断裂错位、折叠箭头方向冲突、异步进度与阶段进度混杂、父行右缘突出、后台监控单任务误显前景动效以及折叠阶段丢失高亮等问题。本次从结构归属、视觉语言与状态语义三方面统一收口：

- **树内一体化与对齐收口（`static/bot.js`、`static/app.css`）**：
  - 将 `_botTaskActivityHtml()` 重构为与 `.bot-tree-stage-row` 同构的树形分支（左侧旋转 `›` 折叠箭头 + `6px` 语义圆点槽位 + 左侧 `后台 ...` 主标签 + 右对齐静默 `心跳/更新 HH:MM:SS` 元信息），展开明细收拢进 `.bot-activity-details` 轻边框卡；同步在 `_BOT_STRUCT_CLASSES` 注册 `bot-activity-details` 以支持静默 DOM 增量更新。
  - 当任务存在阶段子任务树（`hasTree`）时，`_renderLeftMatterRowHtml()` 仅在父任务树展开时把 `.bot-task-activity.is-in-tree` 作为首条 `.bot-tree-branch.is-activity-branch` 纳入 `.bot-tree-children.is-relational`，消除原先两条不同 X 轴（`17px` vs `12px`）的断裂竖线及折叠父行时的悬空残留；平铺无树单任务保留 `.bot-task-activity.is-standalone` 及同源 `└─` 连接线（树混排列表下补 `has-caret-slot` 对齐）。
  - 调整 `.bot-matter-row.has-tree.has-background` 右内边距为 `8px` 并增加 `margin-left: 5px` 间距（置于 `:hover` 与 `@media (hover: none)` 激活态规则之前），使父行 `[● 监控中]` 与下方 `心跳 ...`、`0/3` 及分组计数右缘对齐且悬停操作按钮零重叠。
- **前景与后台状态精准区分（`static/app.js`、`static/bot.js`、`static/app.css`）**：
  - `backgroundButton()` 新增 `is-failed` 区分 `failed`（`--danger-soft` / `--danger`）与 `stale`（`is-alert`，`--warn-soft` / `--warn-ink`），不再让失败或过期按钮沿用蓝色背景；`.bot-task-activity` 同步区分 `.is-alert` 与 `.is-failed`。
  - 修正 `_renderLeftMatterRowHtml()` 的前景执行判定 `isRunning = !isArchived && (m.sub_bucket === 'running' || (grpId === 'running' && !background))`，避免主回合已完成、仅因后台监控移入「执行中」分组的单任务误显前景 `.bot-row-live-ico`。
  - 更新 `_botMatterPreviewAttrs()` 与 `_botSearchStatusMeta()`，当主任务处于前景活跃态（`running` / `blocked` / `urgent` / `decision`）且同时存在后台监控时叠加展示双态（如 `进行中 · 监控中 0/3`），仅后台活跃时按后台真实态与告警色调展示。
- **折叠阶段选态保留（`static/bot.js`、`static/app.css`）**：
  - `_renderLeftMatterRowHtml()` 改按当前可见子节点记录 `hasVisibleActiveChild`；当已选中的子节点位于被折叠或被折入「展开其余 N 项」的阶段内时，为该 `.bot-tree-stage-row` 叠加 `.is-active` 并保留父行 `.has-active-child`，避免整棵树失去选态高亮。

## 验证与已知说明

- **离线单测与 Playwright UI 回归 + 多皮肤真图复核（均通过）**：
  - `PYTHONPATH=. python3 -m unittest tests/test_task_background.py`（7 项通过）。
  - `PYTHONPATH=. python3 tests/verify_task_background_ui.py`（新增 `verify_combined_async_and_running` 覆盖已置顶执行中 + 3 条 `work_track_items` + 后台监控组合、树内展开收起、折叠阶段选态、纯后台单任务无伪前景动效、`stale`/`failed` 语义色、搜索双态及 `390×844` 移动端抽屉；并已完成亮色、暗色 Codex 与 `390×844` 截图真图核查）。
  - 关联 Playwright 回归均通过：`verify_bot_task_pin_ui.py`、`verify_bot_panel_ux_ui.py`、`verify_bot_completed_verify_ui.py`、`verify_bot_task_followup_ui.py`。
- **全仓 CI 门禁（通过）**：`bash scripts/verify.sh --ci` 通过（含卫生/白名单/版本/Skill 完整性、CSP/裸 `<select>` 检查、全仓语法、Node 与 Python 全量单测）。
- **常驻服务说明**：本次仅改动前端静态资源、测试与工程记录（未改动 Python 后端或 Electron 主进程），刷新页面即可生效，无需重启本机常驻服务。

## 恢复办法

回退本次提交并刷新前端页面即可恢复原展示逻辑，无数据库 Schema 或接口契约变更。
