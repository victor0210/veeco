# 2026-12-17：任务追加指令默认立即插队注入，`/queue` 显式排队

- **分支 / Worktree**：`feat/task-steer-default`（基于 `feat/veeco-v0.5.3` `e094f6f`，独立 worktree 避开主目录并行改动）
- **背景与目标**：统一任务会话页、简报页、Bot 聊天定向追问、历史任务召回（`task_recall`）、DAG 节点插话与移动端的追加指令策略：对运行中任务默认立即插队注入并同步更新任务卡片状态反馈；仅在用户显式输入 `/queue <内容>`（或移动端切换排队模式）时入队等待当前轮完成。

## 关键改动与取舍
1. **引擎无关打断重排 + 租约安全取消（`VEECO-ENG-007`）**：
   - 首期不做协议级热注入（5 类执行器均无现成 `turn/steer`），统一通过 `store.steer_task`（复用 `task_action(material, interrupt=True)`）+ `task_sessions` 续接。
   - `workbench/agents.py` 新增 `_ACTIVE_LEASES` 与 `cancel_task_process(tid, *, expected_lease="")`、helper `cancel_and_reset_interrupted`；`agent_core.chat_turn` 在 `store.tx()` 提交后、**`wake_workers()` 之前**执行取消与流重置，消除先唤醒后取消误杀新进程竞态。
2. **多阶段 `stage` 保留与 `review` 回退**：
   - `cur_stage > 0` 为 `review` 阶段时向前退回最近非 `review` 执行阶段，确保修改交由具备写权限的执行者处理；非 `review` 保留 `0..cur_stage-1` 已完成 `steps`。
   - `target_stage > 0` 触发 `maybe_escalate_task_to_build` 升档时不再回退 `stage=0`，避免与 `new_phases` / `task_todolist` 撕裂。
   - `task_sessions._detect_resume_reason` 优先基于 `task_steer:<tid>` 命中 `"mid_exec"`（置于 `lane == "review"` 判断之前）。
3. **`turn_grant` 与 `publishing` 安全边界（`VEECO-PROD-001`）**：
   - 在 `task_action(material)` 入口处（写附件/事件与 `finalize_preserved_draft` 之前）拦截 `publishing`（`interrupt=True`）与 `turn_grant:<tid>`（`409`）。
   - `task_queue.enqueue_message` 同步拒绝 `turn_grant:<tid>`（避免 `finish()` 出队后因 `has_material` / `candidate` 指纹变化永久 `blocked`），并补齐 `"remote"` 状态。
4. **原子 `POST /api/task/queue/steer` 与 `_interject_node`**：
   - 新增单事务 `POST /api/task/queue/steer`（加入 `session_scope.py` 与 `server.py` `wake_workers()` 白名单，剥离响应中的 `cancel_leases`），失败回滚不丢队列项，成功时保留并标记 `task_merged_items` 为 `"running"`。
   - `_interject_node` 统一返回 `(reply_text, cancel_targets, pending_graph_event)`，先判 `/queue` 放行 `publishing`，`emit_graph_event=False` 消重，仅在 `RELEASE node_interjection` 后注册 `after_commit`。
5. **零 DDL 卡片状态反馈（`VEECO-COLLAB-003`）**：
   - 复用 `meta` 表 `task_steer:<tid>`（`restarting` / `injected` / `appended`），在 `snapshot()`、`mobile_snapshot()`、`/api/task/<id>` 暴露可选字段 `steer_feedback`。
   - `finish()` 租约校验后统一入口清理（排除 `sqlite_busy` 重试），并覆盖 `pause`/`stop`/`stop_line_tasks`/`delete_task`/`continue_task`/`finalize_preserved_draft`/`_recover_execution(blocked=True)`。
   - 新增 `bot_hub.sync_matter_on_task_steer` 同步关联追踪事项 `one_line_meta` 与 `running/queued` DAG 节点 `progress_text`。
6. **前端与移动端**：
   - `static/app.js` / `static/slash_plan.js`：补齐 `isBotForm` `/queue` & `/steer` 拦截（`_botTaskAttachmentIds` 跨线复制、`noFallbackScan`、`busy` 锁、`onSuccess` 回调）、`sessionFollowupForm` 透传附件与 `followup` 作用域、`ctxScopeKey`、`/steer` 仅成功后清输入、`sendAgentMessage` 放行 `steered`/`material`、`queuesteer` 改调原子接口并加防重入锁、`getTaskStatusLabel` 对 `queued + restarting` 显示「插队重排中」。
   - `static/bot.js` / `static/app.css`：任务卡新增无内联样式 `.bot-task-followup-steered` 胶囊徽标（复用 `--bot-sig-amber*` Token，严格 CSP 合规）；`fBusy` 补齐 `remote` 并更新运行中追问 placeholder。
   - Android `Models.kt` 补齐 `remote`，`TaskDetailScreen.kt` 在清空输入框前解析 `/queue` / `/steer` 前缀。

## 后续演进（`P2`）
- `codex_client` / `acp_client` 首轮 `thread/started` / `session/new` 提前持久化 `session_id`，进一步减少首轮中断时的全量重跑。
