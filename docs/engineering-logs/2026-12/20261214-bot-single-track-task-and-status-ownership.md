# 2026-12-14 · 多 Bot 任务发起归属（`owner_bot_id`）与单线状态、回执及右栏任务隔离（`v0.5.0`）

## 背景与真实痛点

在多 Bot 真实协作场景（主 Bot `Vixi` + 绑定特定工作线如 `vmeg-tkp` 的专项子 Bot `Tiki`）下，虽然 `P1` 共享记忆与项目习惯适合跨 Bot 互通，但执行态出现明显的「状态与任务记录串线」：

1. **左栏头像蓝点与悬浮卡按项目线共享状态**：原 `bot_group._hydrate_member` 对主 Bot 汇总全局事项、对绑线子 Bot 直接按 `out["line"]` 聚合该工作线全部事项。导致在 `Vixi` 内发起一条 `vmeg-tkp` 任务时，绑定 `vmeg-tkp` 的 `Tiki` 也会同时亮起 `.bot-status-pip.is-running`、悬浮卡显示 `● 推进中 · 1` 并把 `Vixi` 的任务列为自身 `[推进中]`；反之在 `Tiki` 发起任务也会点亮空闲态 `Vixi`，且纯聊天 1 轮会将子 Bot `status` 永久置为 `'running'`。
2. **右栏任务面板与顶栏状态胶囊未按发起 Bot 单线隔离**：右栏 `#botTaskPanel` 原默认 `rightScope: 'all'` 全组混排，即便切至「仅当前 Bot」也只按 `m.line === activeBot.line` 过滤工作线（对主 Bot 与未绑线子 Bot 无效，对绑线子 Bot 仍混入其他 Bot 在同线发起的任务）；顶栏工作动效与 `[Bot | ● N 运行中]` 聚合胶囊同样读取全局或同线运行数。
3. **跨 Bot 自动静默合并与 `⌘N` 新开会话后的回执落点隐患**：同工作线下跨 Bot 发起相似写任务时，`collab.decide_silent_routing` 与 `harness._check_semantic_duplicate` 未区分 `owner_bot_id`，可能跨 Bot 拦截或将子 Bot 任务静默并入主 Bot 事项；同时任务追问/查询汇总回执（`notify_bot_thread_task_attention`）仅按旧卡片所在 `thread_id` 回写，若期间在发起 Bot 内按 `⌘N` 开启新会话，追问会落入已折叠的旧会话或事项子线程。

## 根因收敛与架构落地

严格遵循 `VEECO-COLLAB-003`（零破坏性 Schema 迁移，`/api/state` 与工作台接口只增不破）及 `VEECO-PROD-002`（受限分线协作会话严禁窥探或伪造宿主主 Bot 归属），在 `feat/veeco-v0.5.0` 建立以发起 Bot 为单一真源的单线归属体系：

1. **零迁移归属真源与全量历史无损回溯（`workbench/bot_group.py`、`workbench/store.py`、`workbench/harness.py`、`workbench/goals_plans.py`）**：
   - 新增 `meta` 归属键 `bot:task_owner:<cand_or_task_id>`、`bot:goal_owner:<goal_id>` 与 `bot:matter_owner:<matter_id>`；在 `store.create_candidate`（支持显式 `owner_bot_id` 与所属 `goal` 自动继承，统一覆盖里程碑与终审衍生任务）、`Draft.persist`、`record_task_in_bot_thread`、`ScopedToolbox.draft_candidate`、`fork_task`、`execute_matter_action` 与 `launch_goal` 写时自动打标。
   - `collect_bot_source_ownership(db)` 读时以常数次批量查询合并显式 `meta` 标、`candidates.external = 'agent-' || msg_id` 发起线程与全量 Bot 会话最早的 `bot_task`/`candidate` 派单卡（严格排除状态速查被动 `kind="task"` 卡防串主）；子 Bot 删除归档后未完结任务自动安全回退至 `"master"` 防孤儿丢失，同时完整保留 `ctx_mode='rw'` 的 `P1` `bot_shared_memories` 跨 Bot 经验共享。
2. **左栏运行状态、首屏快照、任务追问回执与跨 Bot 调度防吞并（`workbench/bot_group.py`、`workbench/bot_hub.py`、`workbench/collab.py`、`workbench/secretary_prep.py`、`workbench/session_scope.py`）**：
   - `_collect_matter_overview`、`_hydrate_member` 与 `list_roster_summary`（供 `/api/state` `snapshot_summary` 首屏直出）统一按 `effective_owner_bot_id == member.id` 单线互斥统计，移除绑线子 Bot 按 `line` 共享聚合及纯对话写 `status='running'` 的逻辑。
   - `notify_bot_thread_task_attention` 通过 `_resolve_task_reply_bot_target` 定位发起 Bot 当前活跃主对话线程，确保 `⌘N` 切新会话或专项里程碑提问始终回到发起 Bot 当前聊天流，且非 Bot 工作台独立任务不向任何 Bot 刷屏。
   - `collab.decide_silent_routing` 在跨 Bot（`peer_owner != cur_owner`）时禁止 `merge_into` 与 `attach_to_parent=True`（真文件写冲突仅走独立事项 `sequence_conflict` 排队）；`harness._check_semantic_duplicate` 按当前 Bot 归属过滤去重候选。
   - `build_workspace`、`get_matter_detail`、`snapshot` 与 `mobile_snapshot` 全量水合 `owner_bot_id` / `effective_owner_bot_id` / `owner_bot_name`，支持 `?owner_bot=` 过滤并纳入缓存键；`session_scope` 补齐 `/api/bot/thread/record-task` 与全写接口 `owner_bot_id` 越权拦截及宿主主 Bot 昵称脱敏。
3. **前端右栏单线默认视角、悬浮卡与标题栏聚合灵动岛隔离（`static/bot.js`、`static/views.js`、`static/app.js`、`static/bot_goals.js`）**：
   - `botState.rightScope` 默认设为 `'current'`（右栏「任务」「专项」「最近任务」、搜索、筛选计数与工作线待办角标均按 `_isItemOwnedByBot` 0ms 实时单线过滤，工作线下拉底部仍保留一键切换「全部 Bot」全组视角）。
   - 移除 `_renderBotGroupRailButtonHtml`、移动端顶栏/抽屉、`_resolveBotWorkMotionState` 与 `_fallbackBotSummaryPanel` 中对全局 `counts` 或同 `line` 任务的兜底覆写；`getInAppTaskIslandSnapshot` 升级为按 `botId || '__all__'` 分槽 `Map` 缓存，使自由聊天标题栏 `[Bot | ● N 运行中]` 聚合胶囊与弹层严格反映当前 Bot 自身任务动态。
4. **嵌入式待确认任务草案详情页（`.bot-draft-stage`）重做与长标题视图层收敛（`workbench/harness.py`、`static/bot.js`、`static/app.css`、`static/app.js`）**：
   - 保留 `candidates.title = summary[:100]` 语义语料契约，将多条清单冒号前导语提炼、句读边界收敛及未配对 `「」`/`『』`/`（）`/`“”` 引号闭合统一放在 `_parseBotCandidateDraftContent` + `_closeBalancedTitle` 渲染层（同时提供 `_compact_draft_title` 纯函数复用），既不破坏历史语义回放契约，也同步美化库中既有 100 字草案标题。
   - Bot v4 嵌入式草案视图（`_renderBotCandidateDraftViewHtml` + `.bot-draft-stage`）取代旧版看板 `focusCard`：去除顶部亮蓝粗条与 2 行截断锁定，改为「结构化标题 + 就地 `编辑草案` 按钮 + 紧凑图像缩略图卡 + 全量编号任务要点 + 可折叠原始交办记录 + 全宽验收标准列表 + 极简执行/验收元信息底栏（`忽略` / `确认并派工`）」，并在 `accepted()` / `ignore` / `botdismisscand` / `botconfirmcand` / `editform` 中实时同步 `loadBotWorkspace`。
5. **受限分线协作安全脱敏、草案忽略闭环与事项线程续聊隔离（`workbench/session_scope.py`、`workbench/agent_core.py`、`workbench/secretary_prep.py`、`workbench/secretary_scope.py`、`workbench/server.py`）**：
   - 受限 `lines` 协作会话全面收敛：`session_scope.filter_bot_group_for_session` / `filter_bot_overview_for_session` / `sanitize_reply_for_session` 与 `bot_group.list_shared_memories` / `build_group_prompt_block`、`bot_hub.build_bot_prompt_summary` 及 `agent_core.chat_turn`（透传 `allowed_lines`）严格拦截主 Bot 昵称、全局 `line=""` 共享记忆与未授权工作线记忆。
   - `/api/candidate/ignore` 与 `secretary_prep._sync_local_tasks_and_candidates` 同步归档 `cand:<cid>` 关联 `bot_matters` 记录，`static/app.js` 在右栏事项/带 `data-matter` 卡片入口点击「忽略」后按 `source_fingerprint === 'cand:' + key` 退出至 `'chat'` 并刷新 `{ fresh: true }`，彻底消除幽灵简报残影；同时在 `TurnScope` 中为 `bot == "matter"` 锁定所在事项工作线并防止多条未截断长草案被中途切换污染（`tests/test_matter_draft_and_followup.py`）。

## 验证证据

- **独立验收收敛**：角色三（验收 Agent）经 3 轮只读对抗复验最终 **`PASS`**（`P0 = 0, P1 = 0`；覆盖 `[P0-1]`、`[P1-1..5]` 与 `[P1-R2-1]` 全部清零）。
- **单线归属、跨 Bot 防合并、草案保留与分线安全单测（临时隔离库）**：`PYTHONPATH=. python3 -m unittest tests.test_bot_single_track_ownership tests.test_bot_group tests.test_multibot_context_and_isolation tests.test_peer_mesh_v050 tests.test_matter_draft_and_followup` 全绿。
- **离线调度回放基线**：`PYTHONPATH=. python3 tests/test_routing_replay.py --summary` `460/460` 全绿。
- **Playwright 端到端与深浅双色真图视觉复核（独立进程 + 临时端口）**：`PYTHONPATH=. python3 tests/verify_bot_single_track_ui.py`、`tests/verify_bot_group_ui.py` 与 `tests/verify_in_app_task_island_ui.py` 全绿（覆盖 Dark / Light / `390x844` Mobile 及 `编辑草案` / `忽略` 闭环）。
- **全仓 CI 门禁与常驻服务实测**：`bash scripts/verify.sh --ci` 与 `--staged` 全绿；本地 `local.apliot.server` 重启后 `/health` 与 SQLite 只读 `PRAGMA integrity_check` 通过。
