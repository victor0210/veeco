# 2026-12-14 显式指定引擎验收不擅自切引擎与跨 CLI 模型参数隔离

## 问题根因

1. **显式指定主引擎仍被 L2 独立验收切走**：`create_candidate()` / `harness.py` / `agent_core.py` 等入口在用户只指定主执行引擎（如 `agent="antigravity"` + `model="gemini-pro-orchestrator"`）时，`reviewer` 往往默认为 `"auto"`。当第 2 轮追问触发 L2 `["研发与实现", "独立验收"]` 时，`store.claim()` 进入 `_resolve_auto_agent(..., exclude_runner="antigravity")`，触发 `smart_routing.py` 异构交叉验收规则并自动切到 `codex`。
2. **跨引擎模型参数串台**：`store.claim()` 直接把主引擎的 `task_params:<tid>`（如 `{"model": "gemini-pro-orchestrator"}`）原样喂给阶段切换后的目标引擎 `codex`，且 `agents.py` 的 `codex` / `claude` / `gemini` 执行分支与 `_resolve_runner_params()` 未校验 `model` 归属，导致 Codex 报错 `The 'gemini-pro-orchestrator' model is not supported when using Codex with a ChatGPT account.`。

## 方案设计与取舍

1. **同源保持用户指定引擎（`workbench/store.py`）**：
   - `create_candidate()`：当 `agent` 为具体非路由、非 `local` 执行引擎且未显式指定独立 `reviewer`（或 `reviewer == "auto"`）时，将 `reviewer` 归一为 `agent`；同时保持普通项目对话（`inherit_project_exec=None` 且无显式 `reviewer`）与 Bot 默认继承（`inherit_project_exec=True`）对项目 `review` 场景规则的兼容继承，仅在 `inherit_project_exec is False` 或显式传 `reviewer` 时跳过。
   - `continue_task()` / `fork_task()`：同步将具体 `agent` 下的历史占位 `reviewer="auto"` 归一为 `agent`，保留显式不同的具体 `reviewer` 与切回 `auto` 的路径。
   - `claim()` 运行时兜底守卫：在进入 `computer_use` 与常规路由前，若 `is_review` 且 `agent == "auto"`、无 `scene_config` / `independent_reviewer` 护栏 / 阶段 `dispatch_rules` / 具体 `stage_spec["agent"]`，且任务主引擎 `c["agent"]` 为具体引擎，则直接沿用 `c["agent"]`，无缝保护数据库内历史遗留任务。
2. **跨引擎整包隔离 `task_params` + 单厂商 CLI 模型校验（`workbench/providers.py`、`workbench/store.py`、`workbench/agents.py`）**：
   - `claim()` 在 `c["agent"]` 为具体引擎且阶段路由切换到了不同 `agent`（如显式 `agent="antigravity", reviewer="codex"`）时，整包隔离原主引擎的 `task_params:<tid>`（不把 `model`/`effort`/`speed`/`context_window`/`agent_core` 带入目标引擎，也不再将其作为 `user_params` 覆盖 `dispatch_eval`）。
   - `providers.is_model_compatible_with_cli()` 与 `sanitize_cli_model_params()` 对单厂商 CLI（`codex`/`claude`/`gemini`）拦截明确属于他厂前缀的模型名，同时感知 `APLIOT_CODEX_PROVIDER=deepseek`、`APLIOT_CLAUDE_EXTERNAL_PROVIDER` 与 `ANTHROPIC_BASE_URL` 环境变量；多厂商 CLI `antigravity` 不按前缀误杀。
   - `agents._resolve_runner_params()`、`set_live_activity()` 及 `codex`/`claude`/`gemini` 执行分支统一接入校验，防止外源模型串台或污染 `_perf` 指标。

3. **前端阶段引擎与模型参数展示同源对齐（`static/views.js`、`static/agent.js`、`static/office.js`）**：
   - 修复历史遗留任务（`agent` 为具体引擎、`reviewer="auto"`）停在「独立验收」阶段时，前端 `resolveSessionFollowupExecState` / `activeCfgAgent` / `office.js:resolveTaskEngine` 把 `reviewer="auto"` 当成切回自动调度并清空 `model_params` 的脑裂问题；当显式指定不同 `reviewer` 且无 `review` 场景覆盖时，不再把主引擎 `t.model_params` 错配到 `reviewer` 上。

## 验证记录

- 离线单测：`tests/test_explicit_engine_review_and_model_isolation.py` 覆盖显式引擎保活、历史库任务兜底、`continue_task`/`fork_task` 归一、`agent="auto"` 异构交叉验收不回归、显式跨引擎全参数隔离、`composer_models` 项目 `review` 继承、单厂商 CLI 兼容校验、`agents.run_agent` 无外源 `-m` 参数，以及前端 `views.js` / `office.js` 阶段引擎与参数解析对齐；联动回归 `test_smart_routing.py`、`test_p0_p1_shadow_dispatch.py`、`test_composer_models.py`、`test_workflow_hub.py`、`test_line_context.py`、`test_secretary_selection_model.py`、`test_speed_and_scheduling.py`、`test_my_workflows_and_default_routing.py`、`test_task_todolist.py`、`test_turn_quote_fork.py`。
- 静态与契约门禁：`bash scripts/verify.sh --staged` 与 `node --check`。
