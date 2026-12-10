# 2026-12-09 停用本机 oMLX 与后台调度大脑选择逻辑优化

## 背景与根因

1. **本机服务与默认配置残留**：本机 `omlx-server`（监听 `127.0.0.1:8001`）持续运行，且本地 SQLite 配置中 `conn_omlx` 仍处于 `enabled=true`、`active="conn_omlx"`。
2. **模型开关未联动停用后台调度**：前端 `togglemodelworker` 关闭开关时此前发送 `{ enabled: true, worker_enabled: false }`，后端 `resolve_active_provider()` 未校验 `worker_enabled` 且未隔离本地回环服务与 CLI Agent 并发启用场景，导致 Todolist 调度大脑等后台辅助调用继续命中已关开关的本机 oMLX。
3. **残余边界缺陷**：
   - `save_provider()` 部分字段更新（如修改 `pinned_models`）未继承原 `cur.get("enabled", True)`，存在静默重新启用已停用模型的隐患；
   - 前端 `saveprovider` / `testprovider` 无条件传 `set_active: true`，测试或保存本机模型时会抢占 `cfg["active"]`；
   - 已有任务 Todolist 在 `source="heuristic"` 下停用大脑后，`brain_label` 仍残留旧值 `"本机 oMLX 大脑"`，不会自动回退为 `"旁路追踪"`。

## 本次落地变更

- **本机运行态清理**：确认 `omlx-server` 进程已停止、`127.0.0.1:8001` 端口释放，本地 `.runtime/workbench.sqlite3` 中 `conn_omlx` 已置 `enabled=false` / `worker_enabled=false`、`active=""`，并清理两条运行中任务残留的启发式 `brain_label`（回退为 `"旁路追踪"`）。
- **后端选择与保存逻辑加固**（`workbench/providers.py`、`workbench/task_todolist.py`、`workbench/followup_hints.py`、`workbench/ceo_channels.py`、`workbench/goals_plans.py`、`workbench/feishu_proxy.py`）：
  - 新增 `resolve_background_provider()`：统一服务 Todolist 调度大脑、追问提示、飞书蒸馏与目标/CEO 规划，强制要求 `ready` + `worker_enabled` + `manually_configured`，且在已启用 CLI/自定义 Agent 时不静默回退到本机回环模型（oMLX / Ollama / LM Studio）；
  - `resolve_active_provider()` 与 `_determine_active_id()` 同步校验 `worker_enabled`，并优先云端模型；`save_provider()` 关闭时清空 `cfg["active"]`，部分字段更新继承既有 `enabled` 状态；`test_provider()` 测试本机模型不抢占 `cfg["active"]`；
  - `task_todolist._run_brain_monitor()` 在无可用大脑且 `source="heuristic"` 时自动将残留的外部大脑标签回退为 `"旁路追踪"` / `"调度大脑"`。
- **前端开关与保存语义统一**（`static/app.js`、`static/onboarding.js`）：
  - `togglemodelworker` 同步切换 `enabled` 与 `worker_enabled`，文案与状态角标明确展示「已启用 / 已停用」；
  - `saveprovider` 显式写入 `enabled: true, worker_enabled: true` 且由后端按云端/本机规则决定是否置为默认；`testprovider` 改为 `set_active: false` 并优先按 `saved_id` 发起连通性测试。

## 验证证据

- `python3 -m unittest tests/test_task_todolist.py tests/test_providers_onboarding.py tests/test_model_agent_core_toggle.py tests/test_issue_followup.py tests/test_custom_agents_and_models.py` 全绿；
- `bash scripts/verify.sh --quick` 卫生、白名单、版本同步、全仓 Python/JS 语法与 Node 单测全绿；
- 本地 `.runtime/workbench.sqlite3` 执行 `PRAGMA integrity_check` 返回 `ok`，`resolve_active_provider()` 与 `resolve_background_provider()` 均返回 `None`；
- 按 `VEECO-OPS-004` 通过脱离父进程的后台延迟脚本安全重启 `local.apliot.server` 使新后端代码生效。
