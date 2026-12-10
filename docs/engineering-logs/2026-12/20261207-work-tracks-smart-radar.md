# 2026-12-07 智能未竟事项雷达（新会话自动判断 + 定期提炼 + 仅管理未完成）

- **分支**：`dev/pc`
- **动机**：Phase 1 手动点击纳管仍偏向传统手动项目管理；升级为默认对**新会话自动判断是否未完成 + 事件驱动/后台定时自动提炼进展与下一步 + 仅管理未完成事项**的轻量雷达，零历史回扫，支持 1-click 立即恢复 / 暂缓 (Hold) / 取消 / 完成，已完成事项自动移出不打扰。

## 关键架构与取舍

1. **零历史回扫水位线（`work_tracks:radar_since_ts`）**：
   - 首次初始化将当前时间戳写入 `meta`（`work_tracks:radar_since_ts`）；`auto_sync_entity` 与 `sweep_new_sessions` 严格跳过 `created < radar_since_ts` 且未手动纳管的历史会话，确保升级后零噪音。
2. **向后兼容增量列（保持 `PRAGMA user_version=5`）**：
   - `work_tracks.ensure_schema_columns(db)` 增量补齐 `origin` / `user_override` / `override_turn_ref` / `confidence` / `auto_reason` / `last_extracted_at`，支持随时无损回切 `master`。
3. **语义状态机与人工决策护栏**：
   - 状态扩展为 `waiting_me` / `active` / `hold` / `waiting_ext` / `done` / `cancelled`。
   - `cancelled` 与 `meta` 的 `work_tracks:dismissed:<kind>:<id>` 构成防复燃墓碑，自动提炼永不重新拉起用户取消/移出的事项。
   - 用户手动设定的 `hold` 不会被定时扫盘覆盖，仅在设定 `snooze_until` 到期或用户在原会话发出新一轮消息时自动唤醒；手写 `progress_summary`/`next_action`（`summary_source='manual'`）永不被自动覆盖。
   - 自动判别任务闭环交付或用户在会话中明确说「搞定了/完成了」时，自动将 `origin='auto'` 项切至 `done` 静默移出未竟列表。
4. **双入口管理（左侧栏折叠区 +「我的待办」主视图）**：
   - 左侧栏 `#sbTracked` 升级为「未竟事项」折叠区，带顶部「立即提炼」与跳「我的待办」按钮，行内 Hover 提供 1-click 暂缓/取消与悬停进展预览。
   - 「我的待办」新增「未竟事项」主视图 Tab（含自动提炼状态条、待恢复/已暂缓/已结束分段切换与卡片四连按钮），并在「全部待办」首屏直出未竟事项雷达预览区。

## 验证证据

- `python3 -m unittest tests/test_work_tracks.py -v`：5/5 通过（覆盖零历史回扫、闲聊/已完成过滤、新会话自动提取、Hold 尊重与到期唤醒、Cancel 永不复燃、对话完成自动收口、HTTP `/api/tracks/radar/{status,sweep}`）。
- `PYTHONPATH=. python3 tests/verify_work_tracks_ui.py`：通过，桌面亮/暗与 `390×844` 移动端真图复核无溢出、无裸 `<select>`、无内联 `style=`，并当场修复移动端抽屉 `.mc-drawer-trk-row` 右侧角标裁切问题。
- `bash scripts/verify.sh --ci`：全仓语法、Node/Python 单测、CSP 与仓库卫生门禁全绿。

## 后续缺陷修复（2026-12-07）

- **多轮会话点击「加入未竟事项 / 记为未竟」无响应与刷新竞态修复**：
  - 修复 `workbench/work_tracks.py` 读取 `turn_user` / `turn_assistant` 事件正文未解析 JSON（导致预填进展出现原始 `{"round":...}` 及用户指令识别失效）；
  - 修复点击 `+ 加入未竟事项` / 菜单入口在已展开状态下静默关闭以及自动滚回底部的问题，新增视觉聚焦高亮与 `sessionTrackConfirmOpen` 滚动保护；
  - 在 `static/app.js` 新增 `_optimisticTracks` + `applyOptimisticTracks(next)`，防止在途的静默轮询 `refresh()` 覆盖刚保存的未竟事项导致左侧 `#sbTracked` 与顶栏胶囊瞬间回退，并在 `tests/verify_work_tracks_ui.py` 补齐回归断言。
- **未竟事项跟进条移出滚动流（方案 A：顶栏下方实底固定单行条）**：
  - 将 `renderTrackResumeBar` / `renderTrackInlineConfirmBar` 从 `#sessionScroll .session-stream` 与 `#chatScroll .chat-stream` 内部 `position: sticky` 悬浮半透明卡片，移至 `.session-workspace` / `.agent-stage` 顶部的独立实底容器 `.trk-dock-host`（`flex-shrink: 0`，位于 `#sessionScroll` / `#chatScroll` 上方），彻底消除消息滚动经过跟进条背后造成的视觉混淆。
  - 在 `static/views.js` 的 `tryPatchSessionViewInPlace` 补齐 `:scope > .trk-dock-host` 原地补丁与静默轮询焦点保护；`.trk-dock-host` 采用 `scrollbar-gutter: stable` + `max-width: var(--ap-convo-max-w)` 与底部输入卡像素对齐，亮色/暖色用实底 `--bg-subtle`、暗色/Codex 用实底 `--bg-card` 配合 `1px` 底部分隔线，展开态限高独立滚动并加轻量投影。
  - 在 `tests/verify_work_tracks_ui.py` 补齐滚动后 `dockRect.bottom <= scrollRect.top`、非 `sticky`、非半透明实底与零 `backdrop-filter` 回归断言，并完成桌面亮/暗、展开态与 `390×844` 移动端真图复核。
- **升级为桌面端纯顶栏胶囊 + 右上锚定浮层卡（`#appTitlebar .tb-track-pill` + `#apTrackPanel`）**：
  - 彻底移除桌面端消息区上方的 `.trk-dock-host` 横条（移动端 `<= 760px` 保留紧凑 `.trk-dock-host` + `#mcTrackSheet` 底部面板），桌面端改为在 `#appTitlebar` 右侧显示未竟事项状态胶囊 `.tb-track-pill`（与「记为未竟」按钮、父任务回链胶囊 `.tb-track-parent`），悬停展示 `#apPreviewCard` 进展/下一步预览，点击在右上角弹出锚定浮层卡 `#apTrackPanel`（支持嵌套 `#apTrackPopover` 状态切换、拆分子会话、两段式 `Esc` 关闭与 `syncOpenTrackPanel({quiet})` 静默轮询焦点保护），确保消息流完全独立干净。
- **修复 `[VEECO_QUESTION]` 答复后恢复执行重复提问及跨轮次丢失补充答复**：
  - `workbench/store.py` `_current_round_attachments_and_materials` 改用正序输出当轮 `materials`，并在 `claim()` 构造多轮 `conversation` 时按 `turn_user` 事件边界为每轮用户节点归档 `【本轮补充与提问答复】`（保持公开接口 `task_turns()` 原文不变，避免前端重复渲染补充气泡）；`workbench/agents.py` 在 `_build_prompt` 显式注入 `【本轮提问已获用户答复（必读）】` 约束，严禁对已答复的同一问题再次输出 `[VEECO_QUESTION]`。
  - 在 `static/app.css` 补齐 `#apTrackPanel` 子会话关联胶囊宽度收敛与 `@media (min-width: 761px)` `.trk-dock-host` 桌面隐藏兜底，在 `static/mobile_codex.js` 补齐跨越 `760px` 断点自动重绘同步；同步将 `work_tracks._get_autopilot_mode(db)` 改为读取 `workflow_hub._load_stored_hub(db)`，避免 `finish()` 持有 SQLite `BEGIN IMMEDIATE` 写锁期间扫描技能目录导致并发任务提交阻塞。
- **修复解释性小节标题误抓子任务与自动关单清理陈旧自动子项**：
  - `workbench/turn_distill.py` 升级 `DISTILL_SCHEMA_VERSION = 5`，在 `_TODO_SECTION_RE` 判定中新增 `_NON_TODO_HEADING_RE` 排除 `接下来怎么生效 / 为什么 / 根因` 等解释性标题，并在 `_TRIVIAL_STEP_RE` 过滤条件性查看提示与无需操作类句式；
  - `workbench/work_tracks.py` 收紧 `_ACTIONABLE_LOCAL_WORK_RE`（英文词边界与动作前缀约束）并新增 `_CONDITIONAL_NOOP_TIP_RE` / `_EXPLICIT_NOOP_CLOSURE_RE`，在 `auto_sync_entity` 与 `trigger_track_self_review` 关单或刷新时调用 `_prune_stale_auto_items` 清理陈旧未关联自动 `todo` 子项（不动手动子任务与已推进子项），同步收紧 `static/views.js` 顶栏已关单自动胶囊判断 `Math.max(0, tot - dn) === 0`。
