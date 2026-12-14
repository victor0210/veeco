# 专项立项即聊方案、随时改计划与执行中主动风险管控（Co-Planning & Risk Governance）

- **日期**：2026-12-13
- **分支 / Worktree**：`feat/goals-optimization`（基于 `origin/master`）

## 1. 背景与痛点

此前在「发起专项」弹窗填写描述后，点击发起会同步调用 LLM 拆解 2 层树并回到对话页再弹出一次「确认立项并启动首批」卡片，带来 3 个体验与稳定性问题：

1. **创建阻塞无反馈**：同步等待模型拆解约 15–20 秒才关窗，弹窗按钮缺少 spinner 加载态；若项目线绑定本地仓库，启发式兜底还会将非开发类专项误拆为代码开发步骤。
2. **二次确认与不可讨论**：创建即强绑定具体方案，难以先与 Vixi 对齐背景、约束与验收标准再出计划。
3. **定稿后调整与风控偏弱**：节点编辑不支持说明/多前置依赖修改与安全移除，长耗时的 AI 方案调整若占用 SQLite `BEGIN IMMEDIATE` 事务会阻塞队列写入。

## 2. 关键设计与工程落地

1. **即时立项（`status="planning"`）与轻快 Co-Planning 模式**：
   - `POST /api/goal/launch` 新增 `mode="planning"`，支持零任务节点（`<50ms`）立即建档，向 `goal_specs` 增补向后兼容列 `brief` 并写入首条 Vixi 共创引导；个人每周打卡（`weekly_target`）与旧 `/goal` 卡片路径保持向后兼容。
   - 立项后直接进入专项中心共创空态（`.bgt-coplan-empty`）或方案草稿横幅（`.bgt-plan-banner`），可随时点击「先出一版方案草稿」或在右侧流中讨论后生成 2 层进度树与验收 `criteria`，确认满意后再点击「确认定稿并启动」（`action="finalize"`，保留外部首节点人审门禁，不自动外发）。
   - `secretary_pulse` 对 `planning` 状态映射为 `not_started`（`方案共创中` / `待定稿启动`）并置空 `launch_node_id` 防止绕过定稿；`goal_evaluator` 明确拦截未定稿专项。
2. **事务外 3 阶段 AI 共创与并发保活**：
   - `/api/goal/pm-chat` 在 `server.py` 拆分为 `read_goal_pm_chat_context`（短读） -> `compute_goal_pm_chat_turn`（事务外调用模型，支持 `gemini` / `custom_cli` / `codex` / `claude` / `antigravity` / API 模型，严格对齐 Vixi 当前模型及 `composer_models.bot_default`，并将代理超时放宽至 300s） -> `apply_goal_pm_chat_turn`（按 `request_id` 幂等落库）。
   - `_merge_plan_update_safely` 与 `_sanitize_milestone_dag_deps(..., edited_id=...)` 落库前重读最新 `tasks`/`milestones`，强制保留 `done`/`running`/`blocked` 节点状态并按被编辑节点优先断开有向环，防止后台并发推进丢失或成环死锁。
3. **随时增删改计划与主动风险提醒**：
   - 开放 `update_goal_node` 全生命周期修改能力（`title`/`body`/`criteria`/`phase_id`/`owner_type`/`deps` 多前置芯片），新增 `POST /api/goal/node/delete` 暂停关联活跃任务并解绑 `candidates.goal=NULL` 防止 `extra_tasks` 幽灵复活。
   - 新增只读 `_compute_goal_risk_alerts` 产出阻塞波及、逾期/临期、进度滞后与待人工节点提醒（展示于右侧 `.bgt-risk-strip`），并在 `on_goal_task_finished` / `on_goal_task_blocked` 写入去重 `pm_feed` 进度与风险提示；前端加入 `.bgt-btn-spin`、`.bgt-v4-thinking` 实时计时及 iOS/Android 状态文案对齐。

## 3. 验证结果

- 单元与对抗测试：`PYTHONPATH=. python3 -m unittest tests/test_goal_coplanning.py tests/test_goals_plans.py tests/test_goal_engineering.py tests/test_secretary_pulse_kernel.py` 全量通过（31/31）。
- Playwright 全端到端 UI 与截图核验：`PYTHONPATH=. python3 tests/verify_bot_goals_ui.py` 通过（暗色/亮色/390x844 移动端零溢出、无裸 `<select>`、无内联 `style`、无原始三角字符）。
- 实机引擎共创探针：绑定代码仓路径下测试 `"VMEG KA Outreach：梳理北美头部 MCN 名单并完成首轮建联"`，真实 `antigravity` CLI 单次返回 3 阶段 / 6 节点商务拓展方案，无代码模板串味。
