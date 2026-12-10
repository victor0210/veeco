# 2026-12-09 · Bot 右侧面板「进行中」Tab 移除冗余分组标题行

- **背景与目标**：
  - Bot 右侧任务面板切到 `进行中` Tab 后，主列表顶部仍渲染一行 `running` 分组标题（原 `进行中` / `执行中` + 折叠箭头与计数），与上方已高亮的 `进行中 N` Tab 语义重复、占垂直空间。
- **核心改动**：
  - `static/bot.js`：在 `tracking` Tab 下对 `grp.id === 'running'` 启用无标题渲染（`hideGrpHead` + `is-headless` 类），直接移除 `.bot-v4-grp-head` 这一行，并强制 `grpCollapsed = false` 防止历史折叠态导致任务行不可见；保留后端 API `groups[].label` 字段确保多端向后兼容。
  - `static/app.css`：新增 `.bot-v4-grp.is-headless:not(:first-child)` 顶部分割线与间距规则，保证 `running` 列表位于首项时紧贴 Tab 下沿、而上方存在 `卡住 / 超时` 或 `各 Bot 实时进度` 时仍有清晰视觉分隔。
  - `tests/verify_bot_panel_ux_ui.py`：同步断言 `grp:running` 带 `is-headless` 且不渲染 `.bot-v4-grp-head`。
- **验证结果**：
  - `node --check static/bot.js`、`python3 -m py_compile tests/verify_bot_panel_ux_ui.py`、`tests/test_secretary_v4.py`（15 项）全部通过；
  - `tests/verify_bot_panel_ux_ui.py`、`tests/verify_bot_ui.py`、`tests/verify_bot_task_followup_ui.py`、`tests/verify_bot_completed_verify_ui.py`、`tests/verify_bot_single_task_live_ui.py` 全部通过，并在暗色、浅色、移动端 `390×844` 及含 `卡住 / 超时` 混排真实截图中确认无冗余标题行且层级分隔清晰。
