# 2026-12-28 · Veeco 直连代理模式（`feat/veeco-direct`）

## 背景与目标

基于用户与同事反馈：简单数据/状态查询误入研发与独立验收流程，以及 `b8a50bd3` 修复任务同时受过期项目目录绑定（`feat-0.6.0-harness-v3`）、内层/外层双重验收套娃与宿主 `APLIOT_HARNESS_*` 环境变量泄漏影响。

在不覆盖任何既有本地改动的前提下，从 `fix/v072-routing-and-remote-assets`（含 `origin/master` v0.7.2 与当日 3 笔路由/远端预览修复 `b2fc15d`/`25cf7fb`/`249da8c`）独立切出隔离 worktree `feat/veeco-direct`，并无冲突 cherry-pick `feat/veeco-v0.7.0` 未合入远控修复 `3c2f836`（`6f0df61`），实现零中间层「直连代理（`direct`）」模式。

## 独立产品设计评审结论与取舍（`VEECO-PROD-004`）

评审子 Agent 指出 5 项 P0、3 项 P1，全部采纳落地：

- **P0-1 消除 `auto` 黑盒路由**：`direct` 模式下 `_resolve_direct_proxy_engine()` 确定性解析出单一就绪引擎（不走 `smart_routing`，不触发 `plan_with_brain_async`）。
- **P0-2 兼容旧版移动端**：`chat_turn` 在 `direct` 模式创建任务后，同步向 Bot 线程写入精简回执与标准 `task` 卡片；Web 端凭 `direct_task_id` 自动切入嵌入式实时流会话，旧版 iOS/Android 零重编译可见可点。
- **P0-3 避免控件撞车与共享选项串染**：保留共享 `officeModeOptions()` 不变，新增 Bot 专用 `botModeOptions()`；将 `modelRuntimeModeOptions()` 标签改为「纯对话 / 带本地工具」；`flow="direct"` 任务页隐藏冗余审批模式选择器。
- **P0-4 真直连闭环**：强制 `isolate_cli_mcp=False` 透传原生 MCP/Skills；子进程环境剥离 `APLIOT_HARNESS_*`；`continue_task()` 永久锁定 `flow="direct"`；`finish()` 禁用自动 failover 与未竟自审；`native_agent.LocalWorkspaceTools` 对已登记项目目录开放只读 `extra_read_roots`（写操作仍严格限定当前工作区）；受限会话（`allow_host_exec=False`）请求 `direct` 返回 HTTP `403` 而非静默降级 `sandbox`。
- **P1-5/6/7 目录分支可见、非续接 CLI 历史兜底与零污染收尾**：嵌入式直连会话展示 `项目名 · git_branch`（未绑定展示「本机项目自发现」），切换项目自动重置 `task_sessions`，提供「新直连会话」按钮；无原生续接的 CLI（如 `gemini` / `cli:*`）退化为极简纯文本多轮历史回传；`direct` 任务禁用 `task_todolist` 旁路追踪、禁用 `notes`/`knowledge_exports` 写入，并在 `secretary_prep` 归为 `direct_qa`。
- **P2-8 做减法**：不新增 `APLIOT_DEFAULT_APPROVAL_MODE` 环境变量，保持 `veeco_bot:config` 单源真值。

## 主要改动

- 后端：`workbench/bot_hub.py`、`workbench/server.py`、`workbench/agent_core.py`、`workbench/store.py`、`workbench/agents.py`、`workbench/native_agent.py`、`workbench/line_routing.py`、`workbench/secretary_prep.py`、`workbench/providers.py`（补齐 `gemini` CLI 校验与显示标签）。
- 前端：`static/views.js`、`static/bot.js`、`static/agent.js`、`static/app.js`、`static/app.css`。
- 测试：`tests/test_direct_proxy.py`（10 项真实链路单测/集成测试，覆盖以上全部 P0/P1 不变量）。

## 验证记录

- `tests/test_direct_proxy.py`：10/10 通过（含真实 `Store`、`chat_turn`、`claim`、`continue_task`、`finish`、`LocalWorkspaceTools`、`reassign_task_line`、子进程环境剥离与 HTTP `403`）。
- 隔离端口 Playwright 视觉自检（亮色桌面、Codex 暗色桌面、`390×844` 移动端）：零控制台错误、零 CSP 违规、零裸 `<select>`、内容区与输入框水平对齐误差 `0px`、零横向溢出；首轮自检捕获 `confirm()`/`continue_task()` 仍给 `direct` 任务注入 `task_todolist` 旁路追踪（`旁路追踪已完成 3/3 环节`），已当场修复并复核清除。
- 未改动本机常驻 `8765` 服务、`.runtime/` 或其他 worktree。
