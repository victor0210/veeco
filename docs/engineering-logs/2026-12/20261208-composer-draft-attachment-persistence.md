# 2026-12-08 会话输入框图片、上下文卡片与文字草稿跨切换持久化修复

## 问题背景

在任意运行中/已完成会话、对话线程或新会话中挂好图片/文件、文件夹/引用上下文卡片并输入草稿文字后，切换到其他会话、项目、页面或刷新页面再切回，原本挂好的图片、上下文卡片和部分草稿会消失：

1. 旧版 `chatComposerAtts` 与 `chatComposerCtx` 为纯内存全局单桶，`getComposerAttBucket()` / `getComposerCtxBucket()` 在切换 `taskId` 时直接把 `items` 清空，切换 `#agentLine` 时也会主动清空原附带图片。
2. 任务会话文字草稿仅存 `sessionStorage`，`thread:` / `bot:` 会话草稿未持久化；新会话切换 `#agentLine` 时仅搬运文字未搬运附件与上下文；`bot:global` 的 `botState.draftInput` 还会串流到 `bot:matter:<id>` 范围。
3. 静态资源由本机服务 `Cache-Control: no-cache` 实时提供，Electron 桌面端已打开的旧页面需刷新（`⌘R`）加载新前端脚本。

## 关键改动

- [static/views.js](../../../static/views.js)：
  - 将附件与上下文重构为按作用域分桶的 `Map` + `localStorage` 持久化（`veeco_composer_atts.v1` / `veeco_composer_ctx.v1`，单桶上限 40 键按最近更新裁剪）；`followup` / `supplement` / `briefing` 统一映射至 `task:<tid>`，`agent` 按 `draft:<line>` / `thread:<id>` / `bot:global` / `bot:matter:<id>` 隔离。
  - 新增 `moveComposerDraftScope()` 支持新会话切项目时同步迁移附件与上下文；`syncComposerAttStripDom()` 增加当前表单作用域校验防跨会话误刷。
  - `tryPatchSessionViewInPlace()` 在 `quietPoll` 聚焦分支同步更新 `[data-composer-att-strip]`，在替换 footer 时保留 `<textarea>` 焦点与光标选区；`render()` 统一保存与恢复 `draft:`、`thread:`、`bot:` 及 `officeBriefingReplyInput` 草稿。
- [static/app.js](../../../static/app.js)：
  - 任务草稿升级为 `localStorage`（`veeco_task_drafts.v1`）+ `sessionStorage` 双写兜底，新增 `saveAgentScopeDraft` / `loadAgentScopeDraft` / `clearAgentScopeDraft`（`veeco_agent_scope_drafts.v1`）。
  - `#agentLine` 切换时若目标项目无已有草稿/附件，连同文字、附件与上下文一起平滑迁移；移除切项目强制清空图片逻辑；`#sessionFollowupForm` 命中斜杠指令后同步清理草稿；`botState.draftInput` 仅镜像 `bot:global`。
- [static/agent.js](../../../static/agent.js) / [static/bot.js](../../../static/bot.js) / [static/office.js](../../../static/office.js) / [static/slash_plan.js](../../../static/slash_plan.js)：
  - 统一透传 `draftScopeKey` / `matterId`；修复 `botState.draftInput` 串流至 `bot:matter:*`；办公室简报复用同一 `task:<tid>` 附件/草稿桶；`_clearComposerInput()` 同步清理持久化草稿防幽灵回填。
- [tests/verify_composer_draft_persistence_ui.py](../../../tests/verify_composer_draft_persistence_ui.py)：新增端到端 Playwright 回归与暗/亮/`390×844` 视觉验证脚本。

## 验证证据

- 离线语法与 Hygiene 校验：`node --check` 全部 7 个前端 JS、`python3 -m py_compile` 均通过；diff 无裸 `<select>`、无内联样式/敏感路径。
- 端到端 Playwright 回归（离线隔离服务 + 真实 `/api/office/upload`）：
  - `python3 tests/verify_composer_draft_persistence_ui.py` 通过：覆盖运行中任务（多行文字 + 真图上传 + 文件夹卡片）跨项目切换、已完成任务追问、Agent Thread、`bot:global` vs `bot:matter:*` 隔离、新会话切 `#agentLine` 迁移、`page.reload()` 重载恢复、`running -> done` 状态流转继承、单会话删除附件互不影响，以及桌面暗色/亮色与移动端 `390×844` 真图目检。
  - `python3 tests/verify_composer_autogrow_ui.py` 回归通过。
- 本机健康核验：`GET http://127.0.0.1:8765/health` 返回 `{"ok": true}`，`.runtime/workbench.sqlite3` `PRAGMA integrity_check = ok`。
