# 2026-12-14 · Bot 会话内联确认任务草案与低风险自动启动分级

适用分支：`feat/veeco-v0.5.0`（按用户要求将全部改动落地并合入 `0.5.0`，未改动 `feat/veeco-v0.3.0`）。涉及前端 `static/bot.js`、`static/app.js`、`static/app.css` 与后端 `workbench/harness.py`、`workbench/agent_core.py`、`workbench/bot_hub.py`、`workbench/secretary_review.py`。

## 背景与根因

1. **会话卡片内缺少原地确认动作**：在 Bot 聊天流中的待确认草案卡片（`.bot-task-followup[data-status="candidate"]`）中，主体按钮标示「原地确认启动」，但实际触发 `botopentaskdetail` 并跳转至 `.bot-draft-stage` 详情页，用户无法留在当前对话中一键确认启动。
2. **低风险清晰交办缺乏分级自动启动**：历史版本移除 `auto_start_clear_intent` 开关后，所有任务起草统一落回待确认 `candidate`；即使用户以商量/疑问句式（例如结合截图询问某界面角标是否增加数量）提出目标明确、范围聚焦、低风险可逆的小改动，也会多阻断一步手动确认。

## 设计与安全边界

- **会话内一键确认启动（`botinlineconfirmcand`）**：
  - 在 `_renderBotTaskFollowupHtml` 中将待确认卡片主按钮语义回归为 `查看或编辑任务草案`（保留跳转 `.bot-draft-stage` 查看/编辑/忽略草案的完整入口），并在项目切换按钮后新增独立的 `确认启动` 按钮（`.bot-task-followup-confirm`，`data-cmd="botinlineconfirmcand"`）。
  - 处理逻辑使用 `_botInlineConfirmingIds` 防止双击重入，从最新 `data.candidates` 读取实时 `version`（避免在会话内用 `botreassignlinepicker` 改派项目后携带过期 `data-ver` 触发 `409`），调用 `/api/confirm` 后刷新 `/api/state`、同步历史分页卡片并调用 `ensureBotThread(true, curBid)` 原位同步服务端回执文本与工作台快照（`loadBotWorkspace(true, { keepSelection: true, fresh: true, quiet: true })`）、保持 `botState.rightMode === 'chat'` 不切页，并恢复 `.bot-v4-stream-scroll` 滚动位置；遇到 `409` 时同步状态并区分「已启动 / 草案已变更 / 已失效移除」提示。
  - `static/app.js` 发送对话后的工作台刷新改为 `{ fresh: true, keepSelection: true, quiet: true }`，避免覆盖自动启动后的最新会话选中态；`static/app.css` 全量使用设计 Token（严禁内联 `style`），并在 `<=760px` 视口下让 `candidate` 卡片自动换行成两行动作区，避免 `390x844` 窄屏标题被挤压或横向溢出。
- **双层低风险分级自动启动策略**：
  - **语义分级层（`workbench/harness.py`）**：在 `PROMPT` 与 `SELECT_PROMPT` 增补语言无关的 `auto_start` 语义判别标准——当目标项目与对象明确无歧义、诉求聚焦且低风险可逆（含委婉商量/疑问句式）时返回 `"auto_start":true`，高危/破坏性/外部副作用/复杂多阶段或明确仅起草时返回 `false`；单次调用完成判断（符合 `VEECO-ENG-006`），未返回 `auto_start` 的旧模型或轻量 CLI 安全回退为 `False`（符合 `VEECO-ENG-007`），不引入任何语种关键词正则（符合 `VEECO-ENG-008`）。`secretary_review.compare` 放行 `auto_start` 与 `draft_only`。
  - **宿主确定性安全门禁（`workbench/harness.py` / `workbench/agent_core.py` / `workbench/bot_hub.py`）**：必须同时满足 Bot 会话、`allowed_lines is None`（非受限隔离环境）、`live_verified`、`raw_clean`、`user_authored`、`primary_pass`、`not reviewing`、`not draft_only`、`bot_hub` `auto_start_low_risk=True`、无隐私/仅作参考/跨线附件/跨线引用任务/跨线焦点实体、项目与续接上下文未过期（`<=30m`）且归属非 `personal` 已验证项目、单一提议核验无跨线冲突（`not accepted or accepted["line_id"] == dest_line_id`）、执行引擎非 `local/none/chat`、非 `computer_use`、`classify_dispatch_tier in {L0, L1, L2}` 及非破坏性负载，并在内层 `SAVEPOINT secretary_auto_confirm` 中复用 `store.confirm`；若 `confirm` 抛出 `Problem` 自动仅回滚确认阶段保留 `pending` 草案。提交后同步专项与隐式正向学习，并在事务提交后调用 `agents.wake_workers()` 唤醒执行器。

## 三角色评审与验收闭环（VEECO-ENG-011）

- **方案 Review Agent**：预审意见已吸收落地——补齐跨线 `matter` 焦点与 `task_mode=computer_use` 门禁、修复改派项目后的 `cand.version` 同步、补充 `draft_project` → `select` 链路 `auto_start` 传递与 `SAVEPOINT` 异常回退、调整窄屏两行包裹布局及补充 `live` 模型探针。
- **验收 Agent 复核（P0=0，P1=0）**：重点核查并消除了 `select` 环节字符串 `"auto_start": "false"` 的大小写解析边界与 `has_foreign_context` 冗余条件；保留低概率 `P2/P3` 边界为保守回退（例如极少数老旧模型输出 `"1"`/`"yes"` 代替布尔值 `true` 时安全回退为待确认草案，不在宿主侧做宽松模糊解析）。

## 验证记录

- `VEECO_LIVE_EVAL=1 PYTHONPATH=.:tests python3 -m unittest tests.test_inline_draft_confirm_and_graded_autostart -v`：8/8 通过（含真实 `codex` CLI 低风险商量式视觉微调自动启动 vs 高危清库发版阻断对照探针）。
- `PYTHONPATH=. python3 tests/verify_bot_inline_draft_confirm_ui.py`：桌面暗色、亮色及 `390x844` 移动端全流程通过（改派项目后原地确认保持 `botState.rightMode === 'chat'`、零控制台/页面报错、零内联样式、零裸 `<select>`、零横向溢出）。
- `PYTHONPATH=. python3 tests/test_routing_replay.py --summary`：460/460 通过。
