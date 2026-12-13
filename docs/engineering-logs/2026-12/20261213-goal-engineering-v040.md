# Veeco v0.4.0 · Goal Engineering（目标工程闭环 M1–M4）

- 日期：2026-12-13
- 分支：`feat/veeco-v0.4.0`
- 关联版本：`0.4.0`

## 背景与目标

v0.3.x 已有「专项进度树（Goals & Plans）」与秘书调度 Harness，但目标验收仍偏重「过程完成（里程碑打勾）」而非「结果实证（Outcome Contract）」，存在三类缺口：
1. `criteria` 仅为自由文本，缺乏可机验维度与防假完成（Anti-Proxy）约束；
2. 专项拆解依赖 DeepSeek/API 模型，仅安装本地 CLI（Codex / Antigravity / Claude）的用户退化为启发式模板；
3. 里程碑跑完后没有独立于执行者的验收闭环，未达标时无法自动局部补课，也缺乏停机预算保护。

## 关键设计与改动

### M1 · 结果契约 Schema 与 CLI 目标拆解
- [workbench/goals_plans.py](../../../workbench/goals_plans.py)：
  - `goal_specs` 增量向后兼容新增 `outcome_eval_json`、`replan_history_json`、`budget_json`（遵守 `VEECO-COLLAB-003`）。
  - `criteria` 升级为结构化结果契约：`kind`（`command | diff | artifact | rubric | human`）、`verifier`、`anti_proxy`、`required`、`status`、`evidence_refs`、`verified_by`、`verified_at`、`failure_streak`，完全兼容旧版纯字符串标准与移动端字段。
  - `_fast_ai_goal_proposal` 与 `read_goal_propose_context` 新增本地 CLI 路由引擎支持（经 `secretary_pulse._light_transport` 调用 Codex / Antigravity / Claude）。
  - `_normalize_approvals_list` 与 `handle_goal_approval` 新增 `replan_decision` 拍板类型。

### M2 · 独立目标评估器、防假完成门禁与自动补课闭环
- 新增 [workbench/goal_evaluator.py](../../../workbench/goal_evaluator.py)：
  - 严格三段式架构（`collect_goal_evidence_snapshot` 只读快照 → `evaluate_evidence_unlocked` 事务外执行命令与独立评估 → `apply_evaluation_and_replan` 短事务提交与补课派发），绝不在 SQLite 事务内做外部调用。
  - 确定性验证器：`diff`（校验 `code_changes.list_task_turn_changes`，拦截 0 文件改动假完成）、`artifact`（校验持久化 `task_artifacts`）、`command`（`shell=False` 严格白名单，仅在已授权工作线 `root_path` 内运行只读/测试命令，拒绝管道/重定向与破坏性命令）、`rubric`（独立评估器复核，离线安全降级为 `need_human`）、`human`（待人工拍板）。
  - 停机护栏与自动补课：`autonomy == "auto"` 且未触发 `max_replan_rounds` / `max_same_failure_streak` 时，自动追加单点补课节点（`m_replan_{round}_{uid}`）并派单；触发停机条件后停止空耗，生成 `replan_decision` 待拍板卡并将专项置为 `blocked`。
  - 支持单条标准的 `update_criterion_verdict`（人工一键 `pass` 达标或 `reject` 精准单点打回补课）。
- [workbench/agents.py](../../../workbench/agents.py)：Worker `stage_done` 提交后在事务外检测所属专项是否所有启用里程碑已完结，自动异步触发去重的 `schedule_goal_evaluation_async`。

### M3 · 服务端接口与秘书对话目标工程入口
- [workbench/server.py](../../../workbench/server.py)：
  - 新增 `POST /api/goal/evaluate`（事务外执行）与 `POST /api/goal/criterion`（并纳入 `wake_workers` 唤醒列表）；
  - `POST /api/goal/propose` 降级为只读事务读取上下文，避免阻塞写锁。
- [workbench/harness.py](../../../workbench/harness.py) & [workbench/agent_core.py](../../../workbench/agent_core.py)：
  - 新增 `GoalProposal` 与 grounded `intent == "goal"` 分支，返回 `goal_blueprint` 对话卡（必须用户点击按钮确认后才立项，遵守 `VEECO-PROD-001`）。
  - 单任务 `execute` 新增可选 `criteria` 字段。

### M4 · 极简「验收」清单面板与对话立项卡
- [static/bot_goals.js](../../../static/bot_goals.js)、[static/agent.js](../../../static/agent.js)、[static/app.css](../../../static/app.css)：
  - 专项右侧面板新增第 3 个 Tab「验收」，展示总体判定、`重新评估`、防假完成提醒、逐条标准实证状态与证据引用、单条「确认达标 / 打回补课」及「自动补课轨迹」。
  - Vixi 对话流渲染 `goal_blueprint` 立项卡，点击「拆解并立项」无缝唤起专项创建流。
  - 严格 CSP：零内联 `style`、零裸 `<select>`，亮暗双主题适配。

## 验证证据

- **离线/合成单元与集成回归**：
  - 新增 [tests/test_goal_engineering.py](../../../tests/test_goal_engineering.py)：7/7 通过（覆盖增量迁移、CLI 拆解、命令安全白名单、0-diff 防假完成、自动补课与停机升级、单条标准人工拍板/精准打回、秘书 `goal` 意图防注入与 `goal_blueprint` 卡）。
  - 既有回归套件（`test_goals_plans.py`、`test_weekly_goals.py`、`test_secretary_smart_harness.py`、`test_routing_replay.py`）：30/30 通过，调度回放 460/460。
- **Playwright 桌面端真图视觉与交互自检（隔离临时库与端口）**：
  - 亮暗双主题渲染「验收」清单、防假完成告警、自动补课节点与「自动补课轨迹」，0 控制台报错、0 页面异常、0 CSP 内联样式，点击单条「确认达标」实时更新状态通过。
- **工程门禁**：`bash scripts/verify.sh --quick` 全部通过（含版本号同步校验 `0.4.0` 与安全脱敏扫描）。
