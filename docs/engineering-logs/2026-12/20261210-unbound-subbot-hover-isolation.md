# 2026-12-10 · 未绑定单线子 Bot（如 Tiki）悬浮卡与主 Bot（Vixi）任务统计/进展串线修复

- **适用分支**：`dev/pc`
- **涉及模块**：`workbench/bot_group.py`、`static/bot.js`、`tests/test_bot_group.py`

## 根因与真实踩坑

| 观察 | 根因与防回归措施 |
| --- | --- |
| 未绑定具体工作线（`line=""`）的子 Bot（如 `Tiki`）悬浮信息卡显示了主 Bot（`Vixi`）的「进行中 7」、2 条 `推进中` 任务与 `更新于 01:06`，但右上角状态胶囊却为空 | 1. `_hydrate_member()` 原本按 `out["line"]` 查表取值；子 Bot `line=""` 时命中了主 Bot 全局桶 `matter_stats[""]` 与 `top_matters_map[""]`，将全局任务数、事项列表与时间戳串给子 Bot。<br>2. 同期子 Bot 状态徽标逻辑在 `line=""` 时未按全局桶推导 `live_status`，导致 `status` 仍为 `idle`（空闲态隐藏右上角胶囊），呈现「KPI 显示进行中 7 但右上角无状态」的矛盾。<br>3. 前端 `_fallbackBotSummaryPanel()` 与 `_resolveBotWorkMotionState()` 对 `!botLine` 子 Bot 缺少归属过滤，首次渲染与动画也会误继承全局事项。<br>4. `_collect_thread_activity()` 采用全局 `LIMIT` 取消息，主 Bot 高频对话会饿死低频子 Bot 的 `latest_snippet`。 |

## 关键改动

| 改动点 | 说明与影响 |
| --- | --- |
| 后端严格按 Bot 作用域隔离统计与摘要（`workbench/bot_group.py`） | 新增 `_collect_subbot_source_ownership()` 与 `_collect_matter_overview()`：主 Bot（`is_master=True`）聚合全局 `""`；绑定单线子 Bot（`line != ""`）聚合本线 + 自己发起的跨线事项；未绑定子 Bot（`line == ""`）**仅**聚合自身线程/卡片归属的事项与任务，绝不回退主 Bot 全局桶，并下发 `owned_matter_ids` / `owned_task_ids`。 |
| 子 Bot 活跃态与时间窗防饿死（`workbench/bot_group.py`） | 子 Bot `live_status` / `status_label` 统一由隔离后的自身 `matter_stats` 推导（有自身推进中任务时右上角同步亮 `• 推进中 · N` 与蓝点，空闲时保持 `idle`）；`_collect_thread_activity()` 改用 `ROW_NUMBER() OVER (PARTITION BY thread ORDER BY created DESC)` 避免主会话高频消息挤掉子 Bot 最近对话摘要。 |
| 前端悬浮卡兜底与工作动画对齐归属过滤（`static/bot.js`） | `_fallbackBotSummaryPanel()` 与 `_resolveBotWorkMotionState()` 对非主 Bot 仅匹配绑定工作线或 `owned_matter_ids` / `owned_task_ids`，不再把全局 `counts` 或主 Bot 任务算入未绑定子 Bot。 |
| 回归测试覆盖（`tests/test_bot_group.py`） | 新增 `test_unbound_subbot_isolated_from_master_and_tracks_own_dispatched_matters`，同时验证未绑定子 Bot 空闲时不串主 Bot 计数/任务/时间、高频主消息不饿死子 Bot 摘要，以及子 Bot 自己发起任务后准确计入 `tracking=1` 与 `推进中 · 1`。 |

## 验证证据

- **离线 / 自动化回归**：
  - `python3 -m unittest -v tests/test_bot_group.py`：11/11 通过。
  - `node --check static/bot.js`：通过。
  - `bash scripts/verify.sh --ci`：仓库卫生/白名单/版本同步通过、91 个 Python 语法与 39 个 JS/MJS 语法通过、全量 Node 单测通过、Python 单测 578/579 通过（唯一失败为既有无关项 `tests/test_bot_rail_search.py:143`）。
- **独立沙盒 Playwright 视觉复核**：
  - 模拟 `Vixi`（主 Bot，3 项全局推进中）、`Tiki`（未绑定空闲子 Bot，0 项活跃任务 + 1 条自身历史对话）与 `Milo`（未绑定且自发 1 项运行中任务的子 Bot），深色与浅色主题均验证悬浮卡与侧栏角标零串线、零控制台/页面报错。
- **本机常驻服务实测**：
  - `http://127.0.0.1:8765/health` 返回 `ok: true`（后端已重载生效），`.runtime/workbench.sqlite3` `PRAGMA integrity_check` 为 `ok`；直调 `bot_group.build_group_payload()` 验证真实库中 `Tiki` 已恢复 `matter_stats: {todo: 0, urgent: 0, tracking: 0, blocked: 0}`、`status: idle`，且 `summary_panel` 仅展示 `Tiki` 自身的加入记录与最近对话。
