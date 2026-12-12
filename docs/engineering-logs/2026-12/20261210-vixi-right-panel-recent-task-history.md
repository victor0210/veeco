# 2026-12-10 · Vixi 右侧列表集成默认展开的近期任务历史时间流（今天 / 昨天 / 更早）

- **适用分支**：`dev/pc`
- **涉及模块**：`workbench/secretary_prep.py`、`static/bot.js`、`static/app.css`、`tests/test_secretary_v4.py`、`tests/verify_bot_completed_verify_ui.py`、`tests/verify_bot_ignore_and_actions_ui.py`

## 关键改动

| 改动点 | 说明与影响 |
| --- | --- |
| 后端按工作线补齐近期已完成任务历史 | `_sync_local_tasks_and_candidates()` 将 `tasks` 同步查询从全局 `LIMIT 120` 升级为「全部未完成任务优先 + 按工作线分区轮询取最近 60 条可见已完成任务（总上限 500，按 `status != 'done'` 与 `done_rn` 排序防止高频工作线挤掉低频工作线）」，移除历史已完成任务（`direct_qa` / `implicit_pass` / 超 24h `strict_verify` / 既有 `ack:done`）的 24h 丢弃逻辑，使其统一落入 `bucket='archived'` 供回溯且不抬高「待验收」角标；严格基于 `tasks` 表同步，天然排除纯闲聊 `agent_threads` 与手动归档隐藏任务，并在同步与 `build_workspace()` 双处过滤多节点 DAG 关联子任务防重复；`archived_matters` 返回窗口提升至 80 条 |
| 右侧列表默认直接展开时间流（`今天` / `昨天` / `更早`） | `botState.completedOpen` 默认改为 `true`（仍支持点击标题栏折叠/展开），单工作线视图与「全部工作线」视图统一在底部「已完成」区按本地自然日分组展示 `今天` / `昨天` / `更早` 时间流；默认首屏展示前 16 条（确保已选中历史项可见），支持「展开其余 N 项」与「收起历史」；新增 `bot-completed-timeline` / `bot-completed-bucket*` 至 `_BOT_STRUCT_CLASSES` 并赋 `data-bot-key="cgrp:<bucket>"` 保证原地 DOM 补丁零闪烁 |
| 单工作线无进行中事项时紧凑空态衔接 | 当单工作线（如 `vmeg-core`）无待处理/进行中事项但存在近期历史时，顶部空态提示切换为 `.bot-v4-empty-list.is-compact`，消除大块留白，直接衔接下方时间流历史列表 |

## 验证证据

- **静态与门禁**：`node --check static/bot.js`、`python3 -m py_compile` 与 `.runtime/workbench.sqlite3` `PRAGMA integrity_check` 均通过；`bash scripts/verify.sh --ci` 的仓库卫生/白名单/版本同步、91 个 Python 语法、39 个 JS/MJS 语法与全量 Node 单测（45/45）全部通过；Python 单测 577/578 通过（仅既有无关用例 `tests/test_bot_rail_search.py:143` 失败）；`tests/test_secretary_v4.py` 21/21（含新增多工作线补齐/排除纯闲聊单测）及 `tests/test_bot_hub.py` + `tests/test_bot_group.py` 21/21 全部通过。
- **Playwright E2E 与真图视觉复核**：`tests/verify_bot_completed_verify_ui.py`、`tests/verify_bot_ignore_and_actions_ui.py` 与 `tests/verify_bot_matter_parity_ui.py` 全部通过；实测复核了「全部工作线」深色/浅色、单工作线（`vmeg-core` 零活跃态 + `今天`/`昨天`/`更早`）深色及 `390×844` 移动端抽屉真图，时间流分组、校验标签、项目标签、紧凑空态与折叠切换均正常。
- **本机服务自动重启（`VEECO-OPS-004`）**：已通过脱离父进程的后台延迟脚本在回复落盘后自动触发 `launchctl kickstart -k gui/$(id -u)/local.apliot.server`，使后端历史补齐逻辑实时生效。
