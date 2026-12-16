# 2026-12-15 · 专项画布交付摘要的 Markdown 渲染

适用于 `feat/goal-canvas-v0.6.0`。涉及 `static/bot_goals.js`、`static/goal_canvas.js`、`static/app.css` 和 `tests/verify_goal_canvas_ui.py`。

## 问题和处理

Vixi 对话已使用 A2UI 正文渲染。画布任务卡、终验列表、阶段树节点详情仍将交付摘要转义后直接插入文本，导致标题、强调和表格显示 Markdown 源码。统一调用 `renderA2uiProseHtml`，复用协议过滤和安全转义。任务只读取正文，验收和打开任务操作仍由原生控件承载。用户对话和编辑输入保持原文。

节点摘要的 240 字符上限可能截断合计行。仅对达到上限的摘要，在同一专项目标的详情中按任务 ID 查找交付预览并校验原文前缀。匹配时使用最长 500 字符的已有交付预览。到达预览上限时显示省略号，完整交付仍从原任务进入。未改接口、调度与验收逻辑。

## 验证

- 临时数据库和无头 Chromium 下，修复前的任务详情找不到 Markdown 标题元素。修复后走任务完成、事项同步、需介入、专项终验流程，核验五列表格、合计行、粗体、列表和验收入口。
- 复核亮色、暗色 Codex 及 390 × 844 窄屏。窄屏短表头允许换行，宽表只在表格内横向滚动。
- 截图均为模拟数据，未对实际专项执行验收。
- 三组专项浏览器回归 `verify_goal_canvas_ui.py`、`verify_goal_reporting_ui.py`、`verify_bot_goals_ui.py` 通过。
- 首轮全量检查中，后台任务归档用例 `test_long_running_unpinned_matter_survives_archive_limit` 单次失败，当前及原始基线单独复测均通过。最终 `bash scripts/verify.sh --ci` 通过，Python 共 1792 项，跳过 9 项，耗时 230.796 秒。
