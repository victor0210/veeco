# 2026-12-07 修复回答提问/恢复执行后未竟事项状态滞留「待我处理」

- **分支**：`dev/pc`
- **现象**：在任务内提交 `[VEECO_QUESTION]` 答复或恢复执行后，任务已进入 `running`（控制台思考中），但左侧栏「未竟事项」与顶部栏胶囊仍显示黄点「待我处理」。

## 根因定位

1. **状态流转缺少联动同步与 `auto_sync_entity` 单向死锁**：
   - `workbench/task_queue.py:answer_pending_question()` 以及 `store.claim`、`store.finish`、`store.task_action("material")` 中断、`goals_plans`、`agents.poll_browser_takeover_resumes` 等多处状态流转未触发 `work_tracks.auto_sync_entity()`。
   - `workbench/work_tracks.py:auto_sync_entity()` 对 `origin='manual'` 追踪项只做单向 `active -> waiting_me`（`confidence >= 90`），当宿主打回 `running`/`queued` 或已干净收尾时缺少反向切回 `active` 路径；短正文 1 轮 `quick` 任务（`decision='ignore'`）在 `running`/`queued` 时也被 `origin='auto'` 与 `origin='manual'` 分支忽略。
   - `sweep_new_sessions_in_db()` 第 2 条查询仅扫 `origin='auto'`，导致手动纳管的会话在定时扫盘时永远不会对齐状态。
2. **提问键名不匹配与遗留清理缺失**：
   - `work_tracks.py` 查询的是旧键 `pending_question:{eid}`，而 `task_queue.py` 写入的是 `task_question:{eid}`；同时 `store.py`（`resume` / `continue_task` / `finish` / `delete_item`）与 `goals_plans` / `collab` 未同步清理 `task_question:{tid}`，导致已完成任务仍残留脏键。
3. **前端实时状态协调与缓存失效缺口**：
   - `static/app.js` 的 `hasCoreTaskChange` 与 `sesStatusChanged` 未对比 `track`（`id`/`revision`/`state`），SSE 流期间不会刷新陈旧的 `sessionTaskDetail.track_detail`，`todayTracksCache` 也未在 `/api/state` 追踪指纹变化时失效。
   - `static/views.js` 与 `static/mobile_codex.js` 无条件优先 `track_detail`，未与 `/api/state` 下发的最新摘要取高 `revision` / 更新状态；`TodayView` 兜底行与快速跳转、移动端抽屉调用 `trackStateMeta` 时漏传 `hostStatus`。

## 核心改动

1. **`workbench/work_tracks.py`**：
   - 新增 `_active_task_blocker_flags()`，仅在宿主非 `running`/`queued`/`done` 时检查 `task_question:{eid}`（兼容 `pending_question:{eid}`）与 `takeover:{eid}`。
   - 扩展 `_latest_user_turn_ref()` 纳入 `agent_answer` / `plan_approved` / `plan_revised` / `resume`；`update_track()` 人工切状态时清零陈旧 `auto_reason`。
   - `auto_sync_entity()` 补齐 `waiting_me -> active` 双向流转与 `is_live_task + ignore` 收口，并仅对含 `auto_reason` 的自动提拔项做空闲自愈（保留纯手工置顶 `waiting_me` 且永不自动关闭手动跟踪项）；`sweep_new_sessions_in_db()` 同步覆盖所有打开的 `work_tracks`。
2. **后端全链路同步与脏键清理**：
   - `workbench/task_queue.py`、`workbench/store.py`、`workbench/goals_plans.py`、`workbench/agents.py`、`workbench/collab.py`、`workbench/release.py`、`workbench/triage.py`、`workbench/grok.py` 补齐状态切换后的 `auto_sync_entity` 同步与 `task_question:{tid}` 清理。
3. **前端实时协调（`static/views.js`、`static/app.js`、`static/mobile_codex.js`）**：
   - 新增 `pickFresherTrackObj(summary, detail)` 统一在顶栏胶囊、跟进条、浮层面板与移动端抽屉面板取更高 `revision`/更鲜活的 `state` 并合并 `host_status`；`static/app.js` 补齐 `_tracksFingerprint`、`hasCoreTaskChange`、`sesStatusChanged` 与 `todayTracksCache` 自动失效。

## 验证与重启结果

- **离线回归测试**：
  - `python3 -m unittest tests/test_work_tracks.py tests/test_turn_distill_and_preflight.py tests/test_wave1_usage_queue_handoff.py tests/test_workflow_hub.py tests/test_speed_and_scheduling.py -v`：51/51 全部通过（含新增 `test_question_answer_resume_and_manual_track_state_sync` 覆盖 `answer_pending_question`、HTTP `/api/task/question/answer`、短任务 `quick`、历史手动项扫盘自愈与手工置顶保护、孤立问题键、`resume`/`continue_task` 与 `goals_plans`）。
  - `node --check static/app.js && node --check static/views.js && node --check static/mobile_codex.js`：语法全部通过。
  - `PYTHONPATH=. python3 tests/verify_work_tracks_ui.py`：Playwright 桌面亮/暗、我的待办与 `390×844` 移动端真图验证通过（零裸 `<select>`、零内联 `style`、无溢出/裁切）。
  - `bash scripts/verify.sh --ci`：全仓语法、CSP、白名单一致性、5 组 Node 测试及 375 项 Python 单元测试全绿通过。
- **真机 SQLite 现场修复与服务重启（`VEECO-OPS-004`）**：
  - 对 `.runtime/workbench.sqlite3` 执行存量巡检与清理：清理 2 条已完成任务的孤立 `task_question:*` 脏键，并对 `trk_6140b5bd397b`（`92f89913056b014f1ab6d6c5`「寄样升级」）完成同步，`track_state` 已从 `waiting_me` 恢复为 `active`（`auto_reason='任务正在后台推进中'`，`revision=3`）；`PRAGMA integrity_check = ok`。
  - 因当前 Agent 运行在 Veeco 托管任务内，已派发脱离父进程的后台延迟重启脚本，待当前任务结束落盘 1.5s 后自动执行 `launchctl kickstart -k gui/$(id -u)/local.apliot.server` 并核验 `/health`。
