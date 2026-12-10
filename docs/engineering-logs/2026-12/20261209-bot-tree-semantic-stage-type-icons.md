# 2026-12-09 · Bot 任务面板阶段树与单任务按环节/类型差异化语义图标

- **背景与目标**：
  - Bot 右侧任务面板中，展开的多阶段/协同子任务树此前所有运行中阶段与子节点均复用同一通用旋转圆环（`bg-st-ico.is-running`），等待中的子节点（如 `[补改]`）均为通用空心圆（`○`）；同组单任务也固定使用单一 `code` 终端图标，无法一眼区分所处环节（调研/设计/研发/测试验收/直接回复）或任务类型（方案设计/界面视觉/补改编辑/代码实现/文档整理等）。
- **核心改动**：
  - `workbench/secretary_prep.py`：在 `build_workspace()` 中以两次批量 SQL（零 N+1）为活跃 `task:*` 事项增量补齐向后兼容可选字段 `task_flow`、`current_phase` 与 `active_step_title`。
  - `static/a2ui.js`、`static/app.css`：
    - 沿用现有 8 枚 `A2UI_LIVE_*_GLYPH` 动效体系，补齐 `A2UI_LIVE_VERIFY_GLYPH`（盾牌扫描+勾选）与 `A2UI_LIVE_REPLY_GLYPH`（对话气泡+波浪输入点）及 `prefers-reduced-motion` 静态兜底；
    - 将 `.bot-row-live-ico` 与树节点 `.bot-row-glyph` 统一适配全部 `.a2ui-live-glyph`（`13.5px–14.5px`、克制柔蓝点缀色、`is-phase-0/1/2` 错峰相位及 `html.is-win-unfocused` 失焦暂停），并为等待/暂停态新增 `13px` 静态语义线框 `.bot-sem-ico`。
  - `static/bot.js`：
    - 新增 10 类动效 + 13 类静态语义图标集与匹配器（`_botResolveStageGlyphKind` / `_botResolveNodeGlyphKind` / `_botResolveMatterGlyphKind`），按阶段名、协同模式（`补改`→`edit`、`协同`→`think`、`并行`→`branch`、`接续`→`queue`、`续跑`→`followup`）、当前步骤、工作流与任务主题精准匹配图标；已完成保留勾号 `✓`，受阻保留高显著红点；
    - 在 `_botElKey()` 中按 `data-glyph` 就地保活全部 `.a2ui-live-glyph` 与 `.bot-sem-ico`，确保静默轮询与 SSE 刷新零重绘、不重置动画。
  - `tests/test_secretary_v4.py`、`tests/verify_bot_panel_ux_ui.py`、`tests/verify_bot_ui.py`：新增后端 `task_flow`/`current_phase`/`active_step_title` 断言，以及暗色/浅色/移动端 `390×844` 下多环节阶段树、`[补改]` 子节点、多类型单任务差异化图标与静默轮询动画稳定性回归校验。
- **验证结果**：
  - `PYTHONPATH=. python3 -m unittest tests.test_secretary_v4 -v`（15/15）、`tests/verify_bot_panel_ux_ui.py`、`tests/verify_bot_ui.py`、`tests/verify_bot_task_followup_ui.py`、`tests/verify_bot_single_task_live_ui.py` 与 `bash scripts/verify.sh --ci` 均通过；真图复核暗色/浅色/移动端对齐与对比度正常。
