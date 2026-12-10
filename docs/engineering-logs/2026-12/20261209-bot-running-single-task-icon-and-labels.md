# 2026-12-09 · Bot 右侧面板进行中文案统一与单任务 Coding 动效图标

- **背景与目标**：
  - Bot 右侧任务面板中，中栏标签为 `推进中`、分组标题为 `Agent 执行中`，层级文案略冗长且不够统一；
  - `running` 分组下的多阶段任务左侧有展开箭头 `v`，而同组单任务在留白槽（`has-caret-slot`）处为空白，缺少进行中的视觉反馈。
- **核心改动**：
  - `workbench/secretary_prep.py`、`workbench/bot_hub.py`：将 Bot 工作台 `running` 分组标题由 `Agent 执行中` 精简为 `执行中`（与中栏 Tab `进行中` 形成清晰层级区分），并同步运行态文案。
  - `static/bot.js`、`static/app.js`：
    - 将右侧面板中栏 Tab 由 `推进中` 改为 `进行中`（同步空态文案、悬浮预览卡片、Bot 侧边栏摘要、Bot 信息卡 KPI 与任务启动 Toast）；
    - `_botGroupGlyphHtml('running')` 改为返回空串，去掉 `执行中` 分组标题左侧的旋转圆环 icon，避免与下方运行中任务行的动效图标重复；
    - 为 `running` 分组下的非树状单任务行注入复用通用消息流的动效 SVG，并在 `tryPatchBotViewInPlace` 中将 `.bot-row-live-ico` 与 `.a2ui-live-glyph` / `.a2ui-code-glyph` 纳入就地复用白名单，避免轮询重绘重置 SVG 动效。
  - `static/app.css`：
    - 新增 `.bot-matter-row.has-live-ico`、`.bot-matter-row.has-caret-slot.has-live-ico` 与 `.bot-row-live-ico` 样式（含移动端 `@media (max-width: 768px)` 覆盖与 `html.is-win-unfocused` 失焦暂停动画），使单任务动效图标与多阶段任务展开箭头中心 `0px` 对齐、标题左缘 `0px` 对齐且保持 `26px` 紧凑行高。
  - `tests/test_secretary_v4.py`、`tests/verify_bot_task_followup_ui.py`、`tests/verify_bot_panel_ux_ui.py`：同步 `进行中` 文案断言，并补充单任务 Coding SVG 图标存在性、多阶段树防重复、标题/图标像素对齐及静默轮询 DOM 节点保活回归断言。
- **验证结果**：
  - `node --check static/bot.js static/app.js` 与 `python3 -m py_compile workbench/secretary_prep.py workbench/bot_hub.py` 通过；
  - `tests/test_secretary_v4.py`、`tests/test_bot_hub.py`（23 项）通过；
  - `tests/verify_bot_panel_ux_ui.py`、`tests/verify_bot_task_followup_ui.py`、`tests/verify_bot_ui.py` 全通过，并在暗色、浅色及移动端 `390×844` 真实截图中确认 `进行中` Tab/分组标题、单任务 Coding 动效图标及像素对齐表现正常。
