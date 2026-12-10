# 2026-12-09 · 修复交互式选项（`[VEECO_QUESTION]`）输出时实时流卡死需手动刷新才显示

- **问题定位**：
  1. **后端 `store.finish()` 早退漏发 SSE 结束信号**：任务输出 `[VEECO_QUESTION]`、`plan_confirm`、`peer_inquiry`、`takeover`、`review_block`、自动预检/续做等分支在 `finish()` 内提前 `return`，未调用 `stream_bus.publish(tid, "done" / "stage_done", ...)`，导致前端 `EventSource` 收不到结束事件；同时原先在事务提交前发送 `done`，存在前端回拉 `/api/state` 读到提交前旧态的竞态窗口。
  2. **SSE 端点遗漏 `waiting` 终态**：`workbench/server.py` `/api/task/<tid>/stream` 的终态检查集合仅含 `("done", "blocked", "paused")`，遗漏 `"waiting"`，导致 8 秒心跳兜底也永远无法终止已转入 `waiting / agent_question` 的 SSE 流（最长悬停 900 秒）。
  3. **前端旧 `live` 覆盖新 `detail` + 静默轮询永久死锁**：当 `/api/task/<id>` 返回已转入 `waiting`（含 `turn_changes` 与 `pending_question`）的新 `detail` 时，`{...detail, ...live}` 会用稍旧的 `live.status='running'` 覆盖 `detail.status='waiting'`，屏幕上同时残留 `#sessionLiveDraft`、停止按钮与新落盘的文件变更卡；随后轮询里 `sessionTaskDetail` 与新 `live` 已同为 `waiting`，且 SSE 仍未关闭，`sseHandledQuietly` / `sessionStableQuietly` 只刷新左侧栏 `shell()` 而不重绘主视图，直到手动刷新页面才恢复。
  4. **流式输出透出原始协议 JSON**：模型输出 `[VEECO_QUESTION]{...}[/VEECO_QUESTION]` 期间，原始 JSON 直接渲染进 `#sessionLiveDraft` 正文区。
- **核心改动**：
  - `workbench/store.py` / `workbench/team.py`：在 `Store.tx()` 增加线程局部提交后回调 `after_commit()` 与 `emit_stream_signal()`，为 `finish()` 全部早退分支（`agent_question`、`plan_confirm`、`peer_inquiry`、`peer_fallback`、`takeover`、`review_block`、`preflight_decision`、`auto_continue`、`publishing`）及 `guard_blocked` 补齐事务提交后 `done` / `stage_done` 推送。
  - `workbench/server.py`：将 `/api/task/<tid>/stream` 终态集合统一补全为 `("done", "blocked", "paused", "waiting")`。
  - `static/app.js` / `static/agent.js` / `static/office.js` / `static/views.js`：
    - 新增 `mergeTaskWithDetail(detail, live)`，按 `revision` / `updated` 与活跃态->终态迁移优先保留较新字段，同步修复任务会话与像素办公室两处旧 `live` 覆盖新 `detail` 的竞态；
    - 补全 `isTaskDetailStale`、`hasCoreTaskChange`、`sesStatusChanged` 对 `reason`、`pending_question.id`、`plan_status`/`plan_revision`、`peer_inquiry.id`、`takeover.blocked_at` 的比对；
    - 约束 `sseOwnsCurrentTask` 仅对活跃态（`queued`/`running`/`publishing`）生效，并在状态退出活跃态时立即关闭残留 SSE；
    - 在 `#sessionScroll` 标记 `data-task-status` / `data-task-reason`，并在 `refresh()`（含 HTTP 304 路径）新增 `isSessionDomOutOfSync` / `isOfficeBriefingDomOutOfSync` 自愈守卫，检测到残留 `#sessionLiveDraft` 或缺失 `.ap-qa-card` / `.ap-plan-card` 时自动触发重绘；
    - `tryPatchSessionViewInPlace` 同步维护 `data-task-status`/`data-task-reason` 与停止按钮变更对比（`curHasStop !== nextHasStop`），避免聚焦输入框时停止按钮残留。
  - `static/views.js` / `static/a2ui.js` / `static/bot.js`：新增 `stripStreamingProtocolTags()`（跳过围栏代码块），流式渲染期及 Bot 实时预览同步隐藏完整及半截 `[VEECO_QUESTION]` / `[VEECO_SUMMARY]` / `[VEECO_PEER_INQUIRY]` 标签，并在底部 live tail 提示 `正在生成交互式选项…`。
- **验证结果**：
  - **离线单测与 SSE 集成测试**：`python3 -m unittest tests/test_question_stream_transition.py -v`（3/3 通过，覆盖 `agent_question` / `plan_confirm` 提交后 `done` 事件推送与 `waiting` 态 SSE 即时结束）。
  - **Playwright E2E 与 2× 视觉复核**：`python3 tests/verify_question_live_transition_ui.py` 通过，验证流式期无原始协议 JSON 泄露、后端落盘后无需刷新自动切换为交互式多题卡片、DOM 漂移自愈，以及深色 / 浅色 / `390×844` 移动端真图排版正常。
  - **全仓门禁**：`bash scripts/verify.sh --ci` 通过。
  - **真机常驻服务**：按 `VEECO-OPS-004` 后台延迟重启本机 `local.apliot.server` 并核验生效。
