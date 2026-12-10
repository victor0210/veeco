# Bot 事项详情页与通用 Agent 工作台样式及基础信息对齐

针对 Bot 事项详情页此前存在的 Markdown 原始语法裸露（`###` 标题、`| --- |` 表格与 `<br>` 直接明文输出）、完成态过程卡片与状态条冗余堆叠、表格行泄漏至底部执行日志预览，以及缺少通用工作台用户提问气泡/产物条/代码改动卡/复制底栏等不一致问题，本次将事项详情页整体对齐至通用 Agent 工作台组件与排版契约。

## 关键改动

1. **统一富文本 Markdown 渲染与表格换行支持**：
   - `static/bot.js`：`_botMd()` 改为统一复用通用工作台 `renderOfficeRichText()` / `markdown()`（流式期配合 `stabilizeStreamingMarkdown()` 防抖），全量替换 Bot 事项单任务、多节点 DAG、自由对话、跟进消息及 SSE 增量回填的渲染入口，并统一挂载 `cf-prose reading` 排版容器。
   - `static/views.js`：`markdown()` 增加安全 `<br>` 占位处理与多段单元格宽度估算（`plainCellLen` 按 `<br>` 分段取最长行），修复 Markdown 表格单元格内 `<br>` 被原样转义或撑乱列宽的问题。
   - `static/app.css`：为 `.bot-v4-main .doc-table` 补齐与 `.session-workspace .doc-table` 一致的亮/暗/Codex 边框与内边距规范，消除表格样式割裂。
2. **对齐通用工作台基础信息与完成态收折布局**：
   - `workbench/secretary_graph.py`：`build_single_task_live()` 补齐 `user_prompt`、`user_attachments`、`artifacts`、`turn_changes`、`workspace_dir`、`raw_agent`、`worked_sec`、`delivery_created` 等基础字段；并过滤日志预览中的 Markdown 噪音行，避免交付表格行污染「执行明细与日志」单行摘要。
   - `static/bot.js`：`_renderSingleTaskLiveViewHtml()` 在完成态移除顶部冗余状态/策略条，改为与通用工作台一致的阅读流结构：顶部复用 `renderCfUserTurn()` 用户提问气泡 → 无边框默认折叠的 `a2ui-worked-fold`（`已工作 Xm Ys · 完成 N 步 · 改动 M 文件 ›`，展开后展示策略摘要、步骤里程碑与执行明细日志）→ 去框化交付正文 → 复用 `renderArtifactStrip()` 与 `renderTurnChangesCard()` → 验收操作行 → `session-answer-footer`（含一键复制正文与引擎/时间/项目元信息）；同时在 `_botCleanPreviewText()` 中清洗 `<br>`、表格分隔线与 Markdown 标记。
   - `static/app.js`：`copy` 与 `toggleturnchanges` 指令同步兼容 `botState.activeDetail.task_live`，确保 Bot 事项页内复制交付正文与展开/收起代码变更文件清单可用。

## 验证结果

- **离线/合成回归**：
  - `bash scripts/verify.sh --ci` 全部通过（Hygiene、三端白名单、版本同步、90 个 Python 文件与 39 个 JS/MJS 文件语法、CSP/零裸 `<select>`、全量 Node 单测、510 项 Python 单元测试）。
  - Playwright E2E 与真图视觉复核全部通过：`tests/verify_bot_matter_parity_ui.py`（暗色 Codex、展开过程折叠态、亮色、移动端 `390×844` 实渲真图复核，校验 3 个 `h4.md-h3`、4 行 `table.doc-table`、`<br>` 单元格换行、代码块、嵌套列表、默认闭合 `bot-worked-fold`、`cf-user-pill`、`cf-chg-card`、复制底栏、零裸 `<select>`、零水平溢出及内容/输入区对齐误差 `<= 1.5px`）、`tests/verify_bot_single_task_live_ui.py`、`tests/verify_bot_completed_verify_ui.py`、`tests/verify_bot_ui.py`。
- **真机/常驻服务实测**：
  - `.runtime/workbench.sqlite3` 只读 `PRAGMA integrity_check = ok`。
  - 本地常驻服务 `local.apliot.server` 已按 `VEECO-OPS-004` 重启生效，`http://127.0.0.1:8765/health` 返回 `ok: true`，在线静态资源（`/bot.js`、`/app.css`、`/views.js`、`/app.js`）均已核验为最新代码。
