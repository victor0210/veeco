# 2026-12-14 · 右侧任务面板「任务」Tab 活跃数量角标

适用分支 `ui/bot-rail-task-tab-count`（基于 `feat/veeco-v0.5.0` 隔离开发，遵循 `VEECO-COLLAB-005`）。涉及 `static/bot.js`、单测、Playwright UI 验证与工程记录。

## 原因与实现

右侧任务面板顶部的 `任务 | 专项 N | 最近任务` 视图切换栏中，仅「专项」显示活跃数量，而「任务」旁无计数。本次补齐「任务」Tab 旁活跃任务数字：

- **口径对齐与排除规则**：`_isBotActiveActionableMatter()` 与 `_resolveBotRailActiveMattersCount()` 将活跃任务严格定义为 `bucket === 'tracking'`（执行中 / 卡住 / 未竟追踪 / 等外部回复）加上 `bucket === 'todo' && sub_bucket !== 'recent_done'`（急件 / 待拍板 / 待验收），显式排除 `archived`（`已完成`，含置顶已归档项）、`recent_done`（`近期完成`）与 `info`（`信息箱`）。无活跃任务时不渲染数字。
- **样式与交互一致性**：复用现有 `.bgt-rail-tab-cnt` 样式节点，与「专项」Tab 在字号、等宽数字、行高及激活/非激活色阶上完全一致；切换至「专项」「最近任务」或筛选条件（如「仅进行中」）时「任务」Tab 仍维持当前工作线/Bot 作用域内的活跃任务总数，并在工作线切换、验收归档后实时更新。
- **并发兼容性**：在 `_resolveBotRailActiveMattersCount()` 中同时支持工作线过滤与单轨 Bot 归属判断（`_isItemOwnedByBot`），不修改 `static/app.css`，避免与并行分支改动冲突。

## 验证

- **语法与单测**：`node --check static/bot.js` 与 `PYTHONPATH=.:tests python3 -m unittest tests/test_bot_rail_task_tab_count.py` 全部通过（覆盖零活跃/仅归档、急件+进行中混合、Tab 切换与子筛选保稳、工作线即时切换与子 Bot 作用域）。
- **独立 Playwright E2E 与真图视觉复核**：`tests/verify_bot_rail_task_tab_count_ui.py` 在临时数据库与无头浏览器中验证桌面端（深色 Codex、浅色、工作线切换弹层、实时验收归零、零活跃仅展示「已完成 6」时隐藏数字）与 `390×844` 移动端（零横向溢出、零裸 `<select>`、零控制台报错），并复核全部 5 张渲染截图。
- **同源 CI 全量验证**：`VEECO_DIFF_BASE=feat/veeco-v0.5.0 bash scripts/verify.sh --ci` 全部通过（Python 语法 109 文件、JS/MJS 语法 41 文件、卫生/白名单/版本/Skill 校验、Node 测试与 1600 项 Python 单元测试，7 项因环境依赖跳过，无失败）。
- **注**：原有 `tests/verify_bot_goals_ui.py` 与 `tests/verify_recent_tasks_ui.py` 各自在既有的 `/goal` 草案生成和 `#nav [data-key="bot"]` 入口步骤处因主基线既有流程差异超时，本任务通过上述针对性 Playwright 验证与全量 CI 验证完成覆盖；本机常驻服务当前运行于 `feat/veeco-v0.5.0` 目录（并行任务存在未提交改动），未对其做原地切换或覆盖。
