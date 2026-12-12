# 2026-12-10 · Veeco 调度层统一会话复用、增量续接与冗余复核短路

## 背景与根因

实测任务 `64f3b124bfff04352ecba75b` 在 `[VEECO_QUESTION]` 问答续办仅需清理 Dev Redis 额度时耗时近 6 分钟，暴露出调度层 4 处系统性低效：

1. **缺乏引擎无关的统一会话管理**：Antigravity ACP 每次 `session/new` + 结束即 `session/close`；Codex 每次 `thread/start(ephemeral=True)`；Native Streaming Agent (`model:*`) 每次从单条 `messages=[user]` 起步；仅 Claude CLI 有内存态 `_TASK_SESSIONS` 且重启即失。
2. **续接时重拼全量 Prompt**：即使复用会话，也缺乏增量水位与 Delta Prompt，导致重复发送全量系统规范、项目文档与历史附件。
3. **同阶段问答断层**：`finish()` 写入 `agent_question` 后直接返回，既未写 `steps` 也未写 `turn_assistant`，导致答复后若发生冷启动/切换引擎，提问前已产出的详尽 `detail_body` 丢失。
4. **问答轻量续办仍强走同引擎全量复核**：自动推断的 L2 双步任务在问答答复仅做运维/查询且零代码改动时，仍新开独立会话全量复读旧截图与重跑测试。

## 核心改动

- **统一调度会话注册表（`workbench/task_sessions.py`）**：
  - 持久化至 SQLite `meta`（`task_session:<tid>`，纯增量零破坏），按 `exec` / `review` 双泳道隔离，保证独立验收客观性不受污染，同时让阶段内 Q&A、预检自动拍板、未竟项自审、中段追加、人工接管、验收返工及同任务多轮追问（`continue_task`）统一续接原会话。
  - 严格校验上下文指纹（`runner`、`work_dir`、`exec_mode`、`plan_readonly`）、上下文窗口水位（默认 85% 保护阈值）与 `compact` / `delete` 清理钩子。
  - 记录事件水位（`claim_event_id`）与已投递附件集合（`sent_att_ids`），仅提取增量 `delta_materials` 与新增附件。
- **增量 Delta Prompt + 无损冷启兜底（`workbench/agents.py`、`store.py`、`handoff.py`）**：
  - 新增 `_build_continuation_prompt()`，续接会话仅投递变化部分；同时构造全量 `fallback_prompt`，一旦底层引擎会话失效或被驱逐，自动回退新开会话并注入全量上下文，对用户零报错。
  - 新增 `_current_round_qa_context()`，将同轮 `agent_question.detail_body` 注入 `prior_stage_progress`、`handoff` 与直连模型消息流，消除换引擎/冷启失忆。
- **全引擎统一接入（`acp_client.py`、`codex_client.py`、`claude_client.py`、`native_agent.py`、`agents.py`）**：
  - **Antigravity ACP**：热 worker 保留活跃 `session_id` 实现 0ms 续接；跨进程/重启后调用 `session/resume` 恢复持久化会话（已在 `agy 1.5.28` 实测跨进程召回口令通过）；失败自动回退 `session/new` + 全量 Prompt。
  - **Codex app-server**：持久化任务设 `ephemeral: False`，热进程直接复用内存加载 thread，跨进程调用 `thread/resume`（已在实机 `codex app-server` 实测通过）；失败自动回退 `thread/start` + 全量 Prompt。
  - **Claude CLI**：接入调度层持久化 `resume_session_id`，并在 `--resume` 失效时自动回退无 `--resume` + 全量 Prompt 重试。
  - **Native Streaming Agent / 直连模型 / DeepSeek**：持久化裁剪后的多轮 `messages_snapshot`（含工具调用历史与上轮回复），续接时保持精确前缀以命中模型侧 Prompt Cache。
- **问答后零代码改动冗余自复核短路（`workbench/store.py` + `agents.py`）**：
  - 在 `auto_flow_inferred`、同引擎、无外部目标、无 `independent_reviewer` 护栏、无显式验收指令、且本轮问答答复非代码修改/验收诉求并经 git 快照实测零代码改动且无新产物时，自动跳过冗余同引擎复核并记录 `stage_skip` 事件直接交付；显式多阶段流程、改了代码、或要求修复/验收时严格保留验收。
- **可观测性同步（`workbench/perf_trace.py`、`static/debug_panel.js`）**：
  - 识别 `acp_resumed`、`codex_app_resumed`、`claude_stream_resumed`、`native_stream_resumed` 传输标签，防止误判为冷启动。

## 验证结果

- 真机协议实测：
  - `agy acp`（v1.5.28）：`session/new` -> `session/prompt` -> `session/close` -> 新进程 `session/resume` -> `session/prompt` 成功召回前序口令。
  - `codex app-server`：`thread/start(ephemeral=False)` -> `turn/start` -> 新进程 `thread/resume` -> `turn/start` 均返回成功。
- 自动化测试：
  - 新增 `tests/test_task_session_continuity.py`（9 项全过），覆盖调度层会话复用/泳道隔离/指纹失效/真句柄清理、ACP/Codex/Claude/Native 四类引擎续接与失效回退（含图片附件回退与验收泳道 `review_recheck`）、问答前进展保留与零改动复核短路护栏。
  - 复核补强：修复 Claude `resume_session` 绕过调度层失效守卫、`clear_task_sessions` 按真实 `thread_id`/`open_session_id` 精准驱逐内存句柄、ACP Worker 池优先选用无活跃会话的空闲 Worker 避免误逐热会话、Codex/ACP 续接失效回退时恢复全量图片输入，以及验收泳道返工复核使用 `review_recheck` 提示词并携带最新交付结果 `latest_delivery`。
  - 全量验证 `bash scripts/verify.sh --ci` 通过。
