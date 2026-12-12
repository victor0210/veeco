# 2026-12-10 · 修复短确认词后追加实质补充说明（如 `ok` + `发到线上吧`）误落入轻量模式

- **适用版本 / 分支**：`v0.1.2` · `feat/veeco-v0.3.0`
- **涉及模块**：`workbench/store.py`、`workbench/agents.py`、`workbench/acp_client.py`、`workbench/task_queue.py`、`tests/test_followup_supplement_escalation.py`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| 扩展 `_BUILD_ACTION_RE` / `_BUILD_FLOW_RE` 覆盖发布/部署/合入/回滚动作，并在 `_promote_supplement_and_escalate()` 中自动将补充说明合并升档 | 用户日常两段式发消息（先发 `ok` / `好的`，几秒内补发 `发到线上吧` 或正式方案指令）时，`continue_task("ok")` 先将 `flow` 降为 `quick`，而原 `maybe_escalate_task_to_build` 未覆盖 `发到线上` 等发布动词且对非 `build` 的实质补充不解除 `quick`，导致会话卡在 `L0` 轻量直出。修复后：当主输入仅为轻量确认词且同轮补充为实质指令时，自动合并至 `candidates.body`（UI 气泡仍由 `turn_user` 与 `material` 事件独立渲染，不重复展示），并按需将 `quick` 动态升档至 `build` / `brief` / `research` 及补建 `todolist`。 |
| `_build_prompt()`、MCP 按需解析与 Codex / Antigravity ACP 执行入口联合核查 `job["materials"]`（`_has_substantive_user_materials`） | 原先 `_build_prompt`、`is_pure_ping`、`is_quick_turn` 与 `_execute_claimed_job` 的 `mcp_hub.resolve_servers_for_context` 仅判断 `job["body"]`，忽略同轮 `materials`，不仅注入「若为问候、测试或占位词……不要执行无关的本地命令」轻量提示词、裁剪 `project` / `materials` / `workspace_dir`，还会将 ACP 切至未预热远程 MCP 的冷 `quick` 通道（或将 Codex 切至禁 Shell 沙盒），误导模型认为 `ok` 触发权限降级。修复后凡含实质补充说明一律走完整项目上下文、按需 MCP 解析与主执行通道。 |
| ACP 连接池跨 `main` / `quick` 通道优先亲和已持会话热进程、冷启动首会话串行防 MCP `.tmp` 竞态，并兜底空 `availableModels` 显式 `session/set_model` | 多轮会话若发生 `main <-> quick` 切换，`_try_claim_worker_locked` 现优先跨通道复用已持有 `preferred_session_id` 的热 ACP 进程（`0ms` 续接并保留已就绪的 `vmeg_gateway` 等远程 MCP 连接）；对新冷启动的 `agy acp` 进程仅在首个 `session/new` / `session/resume` 通过 `_COLD_SESSION_BOOT_LOCK` 串行化初始化，彻底消除多路并发预热争抢 `~/.gemini/antigravity-cli/mcp/<server>/*.json.tmp` rename 竞态及远程 MCP 握手风暴；同时当冷启动 `FetchAvailableModels` 超时返回空列表时直接走 `session/set_model` 兜底，消除 `plan model not specified` 异常。 |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| 用户第 2 轮先发 `ok`、7 秒后补发 `发到线上吧`，Agent 回复称「主输入框只有 `ok` 触发轻量模式、未开放 `vmeg_gateway` MCP（`server vmeg_gateway is not allowed in this context`）」 | 1) `ok` 先将任务降为 `quick`，随后补发的 `发到线上吧` 未命中旧 `_BUILD_ACTION_RE` 且 `_build_prompt` / `is_quick_turn` 忽略了 `job["materials"]`，导致会话脱离第 1 轮已预热的 `main` ACP 进程而落入冷启动 `quick` 进程；2) 冷启动时多路 `agy acp` 并发创建首个会话，叠加瞬时网络抖动导致远程 HTTP MCP 与 `FetchAvailableModels` 未能在 `session/new` 前就绪。现已从意图合并升档、`materials` 穿透、跨通道热会话亲和、冷启动首会话串行锁与空模型列表兜底五处闭环防回归。 |
| 托管任务内触发后台重启若仅固定短 `sleep`，可能在回复落盘前提前 `SIGTERM` 当前服务端 | 托管任务内按 `VEECO-OPS-004` 执行脱离父进程的后台重启时，须轮询当前 `task_id` 状态离开 `running` 后再执行 `launchctl kickstart -k` 并校验 `/health`。 |

## 验证证据

- **离线 / 自动化回归**：新增 `tests/test_followup_supplement_escalation.py` 端到端复现「第 1 轮 `build` 交付 -> 第 2 轮先发 `ok` -> 运行中补发 `发到线上吧`」完整链路，执行 `bash scripts/verify.sh --ci` 全量通过（94 个 Python 文件与 41 个 JS/MJS 文件语法检查、60 项 Node 测试、633 项 Python 单测 115.9s 全部 `OK`）。
- **本机常驻服务**：按 `VEECO-OPS-004` 通过脱离父进程且轮询当前任务离开 `running` 态后再触发 `launchctl kickstart -k` 的后台重启脚本自动热重启 `local.apliot.server` 并复核 `/health`。
