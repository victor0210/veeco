# 2026-12-09 · Bot 单任务实时流、旁路步骤提炼与 L0–L3 自适应调度

## 背景与目标

- **原问题**：未命中研发流正则或无代码仓上下文的单引擎任务被折叠为 1 阶段，在 Bot「查看事项」页退化为静态摘要且看不到实时输出；右侧任务看板仅显示不透明的 `单任务` 标签，且缺少项目目录与归属信息；默认 `smart_routing.resolve_route()` 未启用能力矩阵打分。
- **产品北极星**：推动 Bot 成为统一任务管理、调度与协作中心，逐步替代传统树形文件夹式的「Agent 会话」；不为了拆而拆，解耦「过程可见（旁路步骤）」与「执行拆阶段（L0–L3）」。

## 关键实现

1. **P1 · L0–L3 自适应调度与智能路由**（`workbench/smart_routing.py`、`workbench/store.py`）
   - 新增 `classify_dispatch_tier()`（`L0 极速直出` / `L1 单体追踪` / `L2 双步闭环` / `L3 完整编排`）与 `task_dispatch:<tid>` 持久化（向后兼容增量 meta，零 Schema 破坏）。
   - 扩充 `infer_flow()` 对口语化研发/排查/修改/验收表述与代码仓上下文识别，并在 `auto` 推断任务中按档位自动塑形阶段：L1 保持单阶段高效执行 + 旁路步骤，L2 启用 `研发与实现 → 独立验收`，L3 保持多阶段完整编排。
   - 升级 `smart_routing.resolve_route()` 默认启用 `AGENT_CAPABILITIES` 亲和度 + 历史成功率打分，并在 L2/L3 `review` 阶段自动传入 `exclude_runner` 实现异构引擎交叉验收；`REVIEW_PHASES` 补入 `独立验收`。
2. **P0 · 零阻塞旁路步骤提炼（Shadow Steps）**（`workbench/task_todolist.py`、`workbench/agents.py`、`workbench/secretary_graph.py`）
   - 对非 `quick` / `archive` / `local` / 直连纯模型的任务放开旁路步骤追踪（`mode="shadow"`），新增零成本原生信号同步 `sync_from_stream_signals()`（直接消费 `stream_bus` 工具与文本事件推进里程碑）。
   - `secretary_graph.py` 保持 `mode="shadow"` 仅作为行内里程碑展示，不强行伪造 2 列 DAG 节点，同时保留显式计划与多阶段任务的完整 DAG 拓扑。
3. **Bot 单任务实时视图 + 右侧看板弱化项目归属**（`workbench/secretary_graph.py`、`workbench/secretary_prep.py`、`static/bot.js`、`static/app.css`）
   - 新增只读安全的 `get_task_live_snapshot()`，在 `get_matter_detail()` 返回 `task_live`，打通单任务 `stream_bus` SSE 实时流订阅与原地补丁渲染（`_renderSingleTaskLiveViewHtml` + `_syncBotStreams`），运行中默认展开实时执行明细与日志。
   - 新增 `upgrade_l2_verify`（单任务一键升档追加 `独立验收`）与 `retry_task` 事项动作。
   - `build_workspace()` 为工作线与事项附带弱化的 `short_path` 项目目录与 `shadow_progress`（右侧看板以 `L1 · d/t` 替代 `单任务`，并低噪展示项目归属与绑定目录）。

## 验证记录

- 单元测试：`tests/test_p0_p1_shadow_dispatch.py`、`tests/test_task_todolist.py`、`tests/test_smart_routing.py`、`tests/test_my_workflows_and_default_routing.py`、`tests/test_speed_and_scheduling.py`、`tests/test_model_agent_core_toggle.py`、`tests/test_secretary_v4.py`（53/53 通过）。
- 全仓门禁：`bash scripts/verify.sh --ci` 与 Playwright UI 视觉验证 `tests/verify_bot_single_task_live_ui.py`（亮色 / 暗色 / `390×844` 窄屏与一键升档 L2 闭环）。
