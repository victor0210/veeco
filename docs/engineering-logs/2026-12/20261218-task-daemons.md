# 2026-12-18 · 任务关联常驻后台进程（Daemon）托管与状态展示

## 背景与目标

排查长周期托管任务时确认 Veeco 存在 4 处底层缺口：缺少 `task_daemons` 持久化模型与 REST API、缺少多 CLI 对等 MCP 管理工具、ACP 空闲回收 `os.killpg` 可能误杀任务子进程、状态流转仅覆盖“交付即结束”而无常驻态展示与归档前保护。

本改动基于 `origin/master`（`v0.6.1`，`63369b6`）在独立 Worktree `feat/task-daemons` 增量实现，保持 `PRAGMA user_version=5` 与旧客户端/移动端完全兼容。

## 关键设计与取舍

1. **宿主托管与隔离（`workbench/daemons.py` + `workbench/store.py`）**：
   - 新增增量表 `task_daemons`（`id, task_id, line, label, command_json, cwd, pid, pgid, log_path, health_url, status, exit_reason, started_at, updated_at, stopped_at`）及索引。
   - 宿主通过 `subprocess.Popen(..., start_new_session=True, close_fds=True)` 独立进程组拉起进程，彻底脱离 ACP worker 进程组；日志写入 `<store_root>/daemons/<safe_line>/<safe_task>/<daemon_id>.log`（`0o700`/`0o600`、`O_NOFOLLOW`）。
   - `health_url` 仅允许本机回环地址（`127.0.0.1`/`localhost`/`::1`）`http/https` 且禁跟随重定向，防 SSRF。
   - 进程存活与重启接管：维护 `_LIVE_PROCS` 与 `_REAPED_REASONS` 防止僵尸进程与竞态丢失 `returncode:N`；无句柄时通过 `ps` 校验 `pgid`、状态与命令特征防 PID 复用误杀。后台 15s 轻量线程（`app.py` 启动）在 SQLite 事务外探活并将已退出进程迁移为 `exited` + `exit_reason`。
2. **REST API 与会话隔离（`workbench/server.py` + `workbench/session_scope.py`）**：
   - 新增 `GET /api/tasks/<id>/daemons`、`GET /api/daemons/active`、`GET /api/daemons/<id>/logs`、`POST /api/daemons/<id>/stop`，并在默认拒绝白名单 `session_scope.py` 按 `allowed_lines` 强校验。
   - 在 `/api/internal/mcp-hub` 暴露回环鉴权的 `start_daemon`、`list_daemons`、`stop_daemon`，确保所有 CLI 发起的 daemon 均由宿主进程直接托管。
3. **多 CLI 对等 MCP 工具（`workbench/mcp_server.py`）**：
   - 在 `ScopedToolbox` 新增 `veeco_start_daemon`（仅限有 `task_id` 且非 `sandbox`）、`veeco_list_daemons`、`veeco_stop_daemon`（非 `sandbox`），均通过 `_hub_rpc_proxy` 委托宿主并严格按 `line`/`task_id` 隔离。
4. **状态展示、自动归档与确认保护（`workbench/secretary_prep.py` + `workbench/bot_hub.py` + `static/{bot,app}.js` + `static/app.css`）**：
   - 采纳独立产品设计评审结论：`accept` 验收通过时若有运行中 daemon，正常记录验收并同步目标，但保留在 `todo/recent_done` 不直接消失；自动归档窗口/配额清理同样跳过仍有运行中 daemon 的任务；显式 `archive`/`mark_read` 与 `POST /api/archive` 返回 HTTP `409`（`code: active_daemons`），由前端弹出三选一确认框（「取消」「保留进程归档」「停止全部并归档」）。
   - 任务卡片及详情底栏展示 `N 个常驻运行中`（仅默认展示运行中与近期异常退出项，不占用 0 daemon 任务空间）；日志弹窗打开时每 2s 自动尾追并在关闭时清理定时器；遵循严格 CSP 与中性配色。

## 验证

- **集成单测**：`tests/test_task_daemons.py` 8/8 通过（Schema 幂等、独立进程组抗 ACP `killpg`、健康探活 200/503 与 SSRF 拒绝、日志尾行、自然退出 `returncode:0/7` 与摘要投影、归档 409/force/`accept` 保留 `recent_done`/自然退出自动释放、MCP 工具跨线/跨任务 403、REST API 与 line-scoped 会话隔离）。
- **Playwright 视觉与交互 E2E**：隔离临时服务验证亮色、暗色/Codex、`390×844` 移动端（零溢出）、日志尾追弹窗与三选一归档确认弹窗并真图复核；未触碰任何外部常驻任务或 `.runtime/` 数据。
- **全量校验**：`scripts/verify.sh --ci` 覆盖卫生、CSP、白名单、JS 全量测试通过；Python 单测 2004/2006 通过（31 跳过，唯一 2 个子用例失败为既有 `test_issue_followup.py:151` 在周五当天把 `"看板周五给你方案"` 判为 `"due"` 而非 `"promised"`，与本次改动无关）。

## 边界与恢复

- 未修改 `work_tracks.VALID_TRACK_STATES`、`FLOWS` 或 `VERSION`，旧版客户端与移动端零破坏。
- 若需回退，直接 `git revert` 本分支提交即可；新增 SQLite 表 `task_daemons` 为纯增量，旧代码可无损忽略并正常启动。

## Phase 2 · 监督自愈、重启、全局后台薄浮条与全链路精准停止

- **后端（`workbench/{daemons,store,bot_hub,server,session_scope,mcp_server,agents,agy_core}.py`）**：
  - `task_daemons` 幂等增量追加 4 列（`restart_policy`、`restart_count`、`max_restarts`、`last_alert_at`，仍保持 `PRAGMA user_version=5`）。
  - 新增 10MB 日志轮转（保留 `.log.1`）、`restart_daemon`（原地复用配置与日志分隔行）、显式列表轻量 `rss_mb`/`uptime_sec` 采样（热路径 `/api/state` 零开销）、异常退出自动重启（手动 `stop` 绝不触发自愈）及 `bot_hub.notify_bot_thread_daemon_alert` 崩溃告警推送。
  - 新增 `POST /api/daemons/<id>/restart`、MCP `veeco_restart_daemon`（及 `veeco_start_daemon` 的 `restart_policy`/`max_restarts`）、`session_scope.py` 默认拒绝白名单与 `build_notch_status` 的 `running_daemons_count`。
  - 在 `agents.py` 与 `agy_core.py` 系统指令明确注入 `veeco_start_daemon` 托管规范，禁 `nohup`/`setsid`/`&` 逃逸。
- **前端（`static/{bot,app,mobile_codex}.js` + `static/app.css`，经独立产品设计评审 `VEECO-PROD-004` 调整）**：
  - 严格区分语义：停运行中任务/子任务用紧凑 `■`（直接停止，绝不连杀关联常驻 daemon）；停常驻服务用差异化 `停服务` 胶囊（经 `#modal` 轻确认）。
  - 新增输入区上方 Antigravity 风格 `N 个后台运行中` 薄浮条（0 项零 DOM，点行直达对话/子任务，右侧单一语义动作）。
  - Bot 对话内嵌任务卡片（`.bot-task-followup`）支持运行中 `■` 与已交付常驻 `● N 常驻` + `停服务`；右栏运行中主任务行（`.bot-matter-row`）与展开子任务行（`.bot-tree-child`）柔和常显 `■`（不重叠 pin，触屏可用）；历史/归档行不加右栏停常驻按钮。
  - 单任务与多任务 DAG 子节点详情底栏新增「重启」与 `rss_mb`/重启计数展示；`static/mobile_codex.js` 同步 `N 常驻运行中` 徽标。
- **Phase 2 验证**：
  - `tests/test_task_daemons.py` 11/11 通过（含增量列、自动重启+达上限告警、手动 `stop` 不重启、日志轮转、停主任务保留 daemon、`notch` 计数、CLI 提示词、MCP/REST `restart` 与跨线 403）。
  - `node --test tests/bot_*.cjs` 21/21 通过；`scripts/verify.sh --quick` 全绿。
  - Playwright Phase 2 真图复核（亮色、暗色/Codex、停服务轻确认、详情页真实 PID 重启 `54955 -> 55166`、`390×844` 零溢出、0 控制台错误）。
