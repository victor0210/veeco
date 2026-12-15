# 2026-12-14 · 右侧任务面板条目常驻元信息精简与悬停展示项目/操作

适用分支 `feat/veeco-v0.5.3`。涉及 `static/bot.js`、`static/views.js`、`static/app.css` 与任务面板 Playwright 回归测试。

## 原因与改动

右侧任务面板单行任务条目在「全部工作线」与「已置顶」场景下常驻叠加项目短标签（`.bot-row-proj` / `.bot-recent-proj`）、状态与验收来源标签（`.bot-row-meta` / `.bot-verify-tag` / `.bot-recent-tag`）及置顶（`📌`）与快捷验收/归档（`✓`）按钮，挤占单行标题可读宽度。本次精简默认常驻展示，同时保留悬停即时查看项目归属与执行操作的便捷性：

- **任务行默认去噪与悬停项目徽标（`static/bot.js`）**：`_botVisibleRowMeta()` 移除 `fallbackPinnedMeta()` 合成状态尾标、剥离冗余 `待确认 · …` 文案并屏蔽 `pinned` 分组下的重复状态词；`_renderLeftMatterRowHtml()` 移除 `.bot-verify-tag` 并在 `verify` 行统一隐藏行尾验收原因；`已置顶` 内的非运行/非树形待验收、待拍板与阻塞行改为左侧对齐的 `6.5px` 语义圆点（`.bot-row-status-dot`）。跨线/全线视图保留行内 `.bot-row-proj`（不设 `title` 属性以免触发竞争性 `#apTooltip`），单工作线筛选视图继续完全省略 `.bot-row-proj`，完整项目路径与验收来源同步保留在左侧悬停预览卡（`#apPreviewCard`）与任务详情顶栏。
- **最近任务精简与悬停切换（`static/views.js`）**：`renderTaskHistory()` 移除会话行的 `会话` 标签，静息态每行末尾至多保留单个标签（优先展示状态标签，否则展示相对时间），并在跨线/全线视图输出默认隐藏的 `.bot-recent-proj`。
- **静息态极简与悬停按需显现（`static/app.css`）**：桌面端在静息态隐藏 `.bot-row-proj`、`.bot-recent-proj`、`.bot-row-pin-btn`（含 `.is-pinned` 行）、`.bot-row-quick-verify`（去框化改为右侧绝对定位叠加）与 `.bot-recent-pin-btn`，且不预留右侧按钮宽度；仅在 `:is(:hover, :has(:focus-visible))` 时于单行内温和显现项目徽标（`var(--bot-hover)` 半透背景适配亮/暗及绿色近期完成卡片）与操作按钮并预留右间距（同步隐藏已完成/近期完成行与最近任务的被动相对时间，保留执行中进度如 `1/3`）。撤除 hover 离开时的 `opacity` 淡出延时，避免右间距立即复位而图标尚未隐去导致瞬时重叠。触控设备（`@media (hover: none)`）在 `.is-active` 选中行维持项目标签与操作按钮可用。

## 验证与已知说明

- **离线/Playwright UI 回归与多皮肤视觉复核（均通过）**：
  - 9 项 Playwright UI 回归与亮/暗/Codex/`390×844` 真图复核通过：`verify_bot_task_pin_ui.py`、`verify_bot_goal_row_link_ui.py`、`verify_goal_card_and_quick_verify_ui.py`、`verify_bot_completed_verify_ui.py`、`verify_bot_ignore_and_actions_ui.py`、`verify_task_background_ui.py`、`verify_bot_task_followup_ui.py`、`verify_bot_panel_ux_ui.py`、`verify_bot_single_task_live_ui.py`，已实测静息隐藏、悬停显现零重叠及移出后复原。
  - 另有 4 项历史 Playwright 脚本因早期提交改动左侧栏 `#nav` 或筛选弹层单跟踪项展示逻辑而存在前置基线差异（`verify_recent_tasks_ui.py`、`verify_bot_core_fusion_ui.py`、`verify_bot_collab_dag_ui.py`、`verify_bot_ui.py`），本次已同步其 `.bot-row-proj` 相关断言。
- **仓库门禁（通过）**：`bash scripts/verify.sh --ci` 全部通过（卫生/白名单/版本/Skill 完整性、Python 112 文件、JS/MJS 41 文件、全部 Node 单测及 Python 1697 项单测 `OK (skipped=9)`）。
- **常驻服务静态资源说明**：本次仅修改 `static/` 前端资源与测试/日志，运行在同一 Worktree 上的常驻服务直接从磁盘提供静态文件，刷新 Veeco 页面即生效，无需重启后端或桌面壳进程。

## 恢复办法

回退本次提交后刷新前端页面即可恢复原布局，无数据结构或迁移改动。
