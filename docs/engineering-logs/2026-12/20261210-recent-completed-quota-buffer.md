# 2026-12-10 右栏「近期完成」定额缓冲组：解耦已读消提醒与归档淘汰

## 背景与痛点

多任务并发场景下，未手动置顶（Pin）的任务完成后存在两类「秒消失」体验断层：

1. **问答/只读类任务（`direct_qa`）完成直入 `已完成`**：无代码改动的咨询/排查任务跑完瞬间直接写入 `bucket='archived'`，跳过右栏可见分组，刚从 `执行中` 消失便落入默认折叠的 `已完成 (120+)`。
2. **常规交付（`implicit_pass`）点开即归档**：`autoAckDeliveredTask()`（`/api/task/ack`）与 `get_matter_detail()` 将「消费未读完成提醒（`ack:task:`）」与「移入 `已完成` 归档（`ack:done:`）」耦合为同一步动作；用户点进任务看一眼再切去其他运行中任务后，原任务已从右栏消失，只能被迫展开全量 `已完成` 或切去 `最近任务`。

## 核心方案与关键取舍

- **解耦「已读消提醒」与「冷历史归档」**：
  - 被动查看（`POST /api/task/ack` 未传 `verify=true`、`get_matter_detail`）仅写入 `ack:task:<tid>` 消费未读提醒并将条目转为弱化已读态（`is_seen=true`），不再立刻写入 `ack:done:<tid>` 踢出右栏。
  - 问答类（`direct_qa`，`问答直出`）与常规交付（`implicit_pass`，`默许通过`）完成后统一进入 `执行中` 下方的 **「近期完成」**（`todo/recent_done`，不计入 `counts.todo` 待处理角标）。
- **20 条 / 24 小时定额缓冲与自动滑落**：
  - 默认保留窗口升级为 **24 小时内最多保留最近 20 条未置顶项**（`DEFAULT_VERIFY_POLICY.auto_archive_hours = 24`、`max_recent_items = 20`，兼容「Bot 习惯 → 全局规则」显式自定义 `1h / 2h / 4h / 24h`）；超额或超时项在 `_sync_local_tasks` 尾部按完成时间自动滑入 `已完成` 并完整保留各自 `问答直出` / `默许通过` 来源标签。
- **未读/已读双态视觉、未勾除整体绿底高亮与当前选中项兜底可见**：
  - 只要「近期完成」内仍存在未勾除（未点单行 `✓` 或组头「全部归档」）的条目（`hasPendingRecent`），组容器始终保持整体柔绿底色、边框与绿底计数胶囊高亮；未读项显示实心柔绿圆点（`.bot-row-ok-dot`）与组头 `N 未读` 提示，已读项降噪为空心绿环圆点（`.bot-row-ok-dot.is-seen`）。仅当所有近期完成项均已勾除归档、仅剩折叠历史选中兜底项（`.is-fallback-only`）时才退回无边框中性态。
  - 当底部 `已完成` 处于折叠态且用户打开了更早的历史归档任务（含从对话卡片打开的内嵌任务视图 `rightMode === 'task'`）时，「近期完成」自动临时兜底露出该当前选中项（`.is-fallback-active`），保证右栏始终锚定当前上下文。

## 验证证据

- 单测回归：`tests.test_secretary_v4`、`tests.test_bot_semantic_summary` 全量通过（含被动 `/api/task/ack` 已读驻留、问答与常规双来源批量归档保留、22 条并发完成自动淘汰最旧 2 条至 `已完成`）。
- Playwright 真图自检：`tests/verify_bot_completed_verify_ui.py` 覆盖暗色 Codex 皮肤、已读/未读混排态、折叠态历史选中兜底露出、亮色主题与 `390×844` 移动端抽屉。
