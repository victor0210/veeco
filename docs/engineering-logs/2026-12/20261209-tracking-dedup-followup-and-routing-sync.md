# 2026-12-09 · 推进中去重、`未竟追踪` 分组拆分与智能路由改派联动

- **适用版本 / 分支**：`v0.1.2` · `dev/pc`
- **涉及模块**：`workbench/work_tracks.py`、`workbench/secretary_prep.py`、`workbench/line_routing.py`、`static/bot.js`、`tests/test_secretary_v4.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 将无运行中 Agent 的被动追踪项（`active` / `hold`）从 `running`（`Agent 执行中`）拆入独立子分组 `followup`（`未竟追踪`） | 让 `Agent 执行中` 严格只包含真实执行/排队中的任务，避免无后台进程的提醒卡片拉高执行中计数与误导状态判断；前端 `followup` 项不展示旋转执行态，悬停卡明示 `无运行中 Agent`。 |
| 源头封堵 + 同步自愈双层去重 | 在 `work_tracks.is_internal_bot_or_matter_thread()` 层阻断 Veeco Bot 主会话、子 Bot 群组会话与任务事项专属线程进入自动雷达；同步层 `_sync_work_tracks_and_team()` 将已归属任务线程的旧自动记录合并为 `evidence` 并自动结单归档历史双胞胎卡。 |
| `line_routing.reassign_task_line()` 级联同步 `work_tracks` 与专属事项线程 | 配合分配前多信号项目路由（`line_routing`），一键改派所属项目时同步迁移 `work_tracks`、`work_track_items`、`bot_matters`、`bot_task_nodes` 及事项专属线程的 `line`，同时保护全局 Veeco Bot 与子 Bot 群组会话不被误改。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 同一任务在「推进中」同时出现 `0/2` 任务卡与 `追踪中` 双胞胎卡，且 `Veeco Bot` 主会话也被标为 `追踪中` | 旧同步逻辑只对 `entity_kind == "task"` 去重，未检查 `entity_kind == "thread"` 是否已被 `bot_matters.thread_id` 占用；雷达扫描亦未排除 `bot:thread:*` / `veeco_bot:active_thread_id` / `bot_group_members`。现已补齐 `is_internal_bot_or_matter_thread()` 与 `_find_matter_by_thread_id()` 去重并在 `tests/test_secretary_v4.py` 加入完整回归用例。 |
| `waiting_ext` 状态在同步层误写为 `waiting_other` 导致部分外部等待项落入执行中 | 兼容 `("waiting_ext", "waiting_other")` 统一映射至 `sub_bucket="waiting_ext"`（`等外部回复`）。 |
| 点击 `track:*` 卡片的「标记完结（`accept`）」未回写 `work_tracks.track_state='done'` 导致下次同步复活 | `execute_matter_action()` 在 `accept` / `archive` / `mark_read` 时同步关闭关联 `work_tracks`（含 `source_fingerprint='track:*'` 与 `bot_matter_links`），并在 `_sync_work_tracks_and_team()` 末尾自动归档底层已完结的残留 `track:*` 卡片。 |

## 验证证据

- **离线 / 自动化回归**：
  - `python3 -m unittest tests/test_secretary_v4.py tests/test_work_tracks.py tests/test_line_routing.py`（34/34 通过，含 `test_tracking_dedup_followup_bucket_and_line_reassignment_sync`）。
  - `node --check static/bot.js` 与 `py_compile` 语法全过；已通过 `tests/verify_bot_ui.py` 生成的 `10-bot-v4-direct-dispatch-tracking.png` 核验右侧「推进中」分组样式与对齐。
  - `bash scripts/verify.sh --ci` 静态卫生、白名单一致性、版本同步、全仓 Python/JS 语法及 41/41 Node 测试全部通过；Python 全量单测 523/529 通过（6 项失败/错误均为 `test_browser_pool` / `test_relay_tunnel` / `test_custom_agents_and_models` / `test_streaming_and_native_agent` 无关既有项）。
- **真机 / 常驻服务实测**：
  - 本机常驻服务 `http://127.0.0.1:8765/health` 返回 `ok: true`（全部 16 个子系统正常），`PRAGMA integrity_check` 返回 `ok`。
  - 只读核验本机 `.runtime/workbench.sqlite3`：历史泄漏的 `trk_e9b1eab650b7`（智能调度策略双胞胎）与 `trk_4c075533ac3b`（Veeco Bot 主会话）均已自动自愈为 `done` 且对应 `track:*` 卡片归档，当前「推进中 → Agent 执行中」仅保留真实运行中任务。
