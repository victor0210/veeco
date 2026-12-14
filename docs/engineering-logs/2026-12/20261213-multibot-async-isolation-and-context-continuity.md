# 2026-12-13 · 多 Bot 并发切换视图隔离、重绑工作线待选项衔接与跨天单项目连续承接（`v0.5.0`）

## 背景与真实痛点

在多 Bot（主 Bot + 专项子 Bot）真实高频穿插使用中，暴露出三类相互叠加的体验与状态机断层：

1. **在途请求跨 Bot 切换导致视图与草稿串台**：在子 Bot 发送消息请求 `/api/agent/chat`（或 `dispatchNewSessionTask` 路由预检）期间切回主 Bot，原全局单例 `_botThreadPromise` 与 `sendAgentMessage` 未快照发送时刻的 `sendingBotId` 及视图归属，导致子 Bot 线程历史与回复直接覆写主 Bot 当前的 `botState.thread` / `activeThread`，并以主 Bot 头像和名字渲染出子 Bot 的对话流。
2. **子 Bot 发出 `draft_project` 后重绑工作线并回复短别名丢失上下文**：未锁线子 Bot 发出待选项目卡（`draft_project`）后，用户将子 Bot 绑定至目标工作线并回复唯一分段短别名（如 `"tkp"` 指代 `vmeg-tkp`）。因重绑触发 `bot_group_members` 代次递增改变 `TurnScope.owner`，`filter_history` 丢弃上一轮待选卡，且 `_selected_project` 未覆盖不在 `presented[:3]` 内的唯一分段短别名，导致待起草需求断链、退化为无上下文寒暄。
3. **未锁线子 Bot 历史任务卡失明与跨天（`>30m`）单项目延续不智能**：`line_contexts` 首次绑定本地仓库目录时触发器 `secretary_epoch_root_first` 将初始 `generation` 置为 `1`（而非 `0`），且 `verified_cards` 跳过了未锁线子 Bot 的无回执任务卡水合，致使子 Bot 自身历史任务卡对模型与宿主不可见；同时跨天（`30m < age <= 72h`）单一项目明确跟进在模型已识别目标项目时仍跌落至多选反问，且纯文本 `draft_project` 未将模型唯一项目提示置顶进 `presented[:3]`。

## 根因收敛与架构落地

严格遵循 `VEECO-PROD-001/002`（跨天延续须经人工确认、按组织线与目录代次严格隔离）与 `VEECO-ENG-008`（零关键词补丁、语言无关结构与集合契约），在 `feat/veeco-v0.5.0` 完成全链路修复：

1. **前端按 `botId` 与右侧面板模式隔离在途异步生命周期（`static/app.js`、`static/bot.js`）**：
   - 将全局单例 `_botThreadPromise` 升级为按成员隔离的 `_botThreadPromises[bid]`，`ensureBotThread` 缓存命中与异步落盘仅在目标 Bot 仍为当前激活视图时更新 `botState.thread` / `activeThread`。
   - `sendAgentMessage` 与 `dispatchNewSessionTask` 在首个 `await` 前快照 `sendingBotId`、`sendingIsMatterChat`、`sendingMatterId`、`sendingDispatchLine` 与执行器配置；乐观插入、成功落盘、失败回滚与 `#agentInput` 草稿/附件恢复严格绑定至 `botState.memberThreads[sendingBotId]` 与对应 `agentScopeKey`，非事项主对话回调写 `activeThread` 统一校验 `botState.rightMode === 'chat' && !botState.activeDetail?.thread?.id`。
   - `_selectBotMember` 切走时若存在打开态 `pendingRouteChoice`，在 `render()` 前后原子回填原 Bot 作用域草稿与附件桶，防止 `views.js` 快照空输入框清空原草稿。
2. **作用域跨代次连续性与严密隐私/目录重绑围栏（`workbench/secretary_scope.py`、`workbench/context_engine.py`、`workbench/bot_hub.py`、`workbench/bot_group.py`、`workbench/agent_core.py`）**：
   - 保持 `TurnScope._identity()` 与 `TurnScope.verify()` 推理中途并发重绑 `409` 硬围栏不变；`record_task_in_bot_thread` 为任务卡片写入实时目录 `binding` 指纹。
   - `TurnScope.filter_history` 在未锁线态严格要求 `rec_owner == self.owner`（阻断从 `ro`/未共享线解绑至全局 `rw` 时的跨代次泄密），在锁线态允许同子 Bot 承接同线有效 `binding` 历史，以及无私密/无跨线引用与外线附件（`rec_result == "ok"`）的兼容 `draft_project` / `inspect_project` 待选卡；对无回执任务卡在未锁线与锁线下统一校验 `candidates.line` 与目录 `binding`/初始代次（`generation <= (1 if root_path else 0)`）。
   - `agent_core` 确保 `private=True` 轮次即使产出选线卡仍记为 `outcome="private"`；`harness` 在 `history`、`working_state`、`topic_summaries` 或 `verified_cards` 触及任何 `lines.share == 0` 项目时统一置位 `hydrated_unshared=True`，阻断 `decision_line == ""` 全局共享记忆回写；`bot_group` 在子 Bot 换线时过滤异线/未共享 `private_context` 并重置旧线自动 `focus_title`。
   - `context_engine` 为 `TopicFrame`、`OpenOffer` 与 `ArtifactShelf` 记录 `scope_owner`/`scope_locked`，并在 `eff_line` 落定的 `execute`/`goal`/`inspect` 轮次同步将待选项目 `OpenOffer` 归约为 `accepted`。
3. **全项目唯一分段短别名统一契约与跨天 `Tier 2b` 印证承接（`workbench/harness.py`）**：
   - 基于全量 `lines` 构建无关键词表的分段归属映射（排除跨项目全名与无连字符子串碰撞，保留多归属歧义前缀信号），通过 `_resolve_project_token` 统一贯通 `_selected_project`、`_workspace_line`、`status`、`workspace`、`goal`、`inspect` 与 `execute`（含多项目并提禁止静默自动开跑与歧义前缀强制 `draft_project`）。
   - 修复未锁线子 Bot `verified_cards` 水合及 `Tier 3` `topic.op in ("new", "switch", "cancel")` 防串线守卫；新增 `Tier 2b`（`30m < age <= 72h` 可见对话窗单一项目无冲突且经本轮模型 `project`/`summary` 双向印证）直接生成 `stale_prior=True` 待确认 `candidate` 卡（严守 `VEECO-PROD-001` 绝不静默直跑）；纯文本 `draft_project` 将模型唯一项目提示置顶至 `presented[0]`。

## `veeco-dev-goal-skill`（`VEECO-ENG-011`）三角色闭环纪要

1. **方案预审（独立 `方案 Review Agent`）**：编码前检出仓库初始 `generation == 1` 触发器不变量、推理中途 `TurnScope.verify()` `409` 围栏保持、全量 `lines` 前缀防碰撞、`open_offers` `accepted` 状态机死分支与 `finally` 输入框回写等 6 项关键边界，全部前置合入。
2. **对抗验收与二轮收敛（全新物理隔离 `验收 Agent`）**：首轮通过离线多轮探针、Playwright 异步矩阵与 `VEECO_LIVE_EVAL=1` 真 CLI 实测验通三大原始痛点，同时对抗检出 `P0 = 2`（解绑未共享线/`private` 选线卡/换线 `private_context` 越界泄露、未锁线无回执卡目录重绑后 `<=30m` 误自动启动）与 `P1 = 2`（唯一短别名在顶层 `status`/`inspect`/`execute` 契约统一、`pendingRouteChoice` 切 Bot 丢草稿与同 Bot 事项详情 `activeThread` 覆写），并将 `P2 = 1`（全局 `isChatSending` 单并发发送锁）、`P3 = 1`（双字符英文短词不作为自动别名）按防过度优化规则划为 `REPORT_ONLY`。系统性修复并补齐回归单测与 Playwright 用例后交 `验收 Agent` 二轮复验收敛。

## 验证证据

- **专项单测、对抗回归与真 CLI 实测**：`VEECO_LIVE_EVAL=1 PYTHONPATH=.:tests python3 -m unittest -v tests/test_multibot_context_and_isolation.py`（8 项全绿）。
- **前端多 Bot 在途切换 Playwright E2E 与真图自检**：`PYTHONPATH=.:tests python3 tests/verify_multibot_async_switch_ui.py`（正常响应、502 失败回滚、`pendingRouteChoice` 切走保留草稿、同 Bot 事项详情 `activeThread` 隔离 4 场景全绿，深浅双色截图自检通过）。
- **全量秘书、Bot、543 上下文基准与 460 路由回放**：920 项单测 `OK` + `tests/test_routing_replay.py` `460/460` 全绿 + `bash scripts/verify.sh --quick` / `--staged` 全绿。

## 补充：`origin/master`（`v0.4.1`）全量汇入 `0.5.0` 与 Antigravity `Orchestrator` 轻通道超时修复

1. **`origin/master`（`v0.4.1`）与未合入改动统一归并 `feat/veeco-v0.5.0`**：将 `origin/master`（含 `v0.4.1` 发布加固、手机端看板左滑任务操作与右滑返回、`_VERIFIER_COMMANDS` 目标验收命令白名单与版本并发锁、`_DRAFT_IN_CURRENT_PROJECT` 目录指纹过滤、Org Hub 与 Pillow CI/打包配置及 `v0.2.0..v0.4.1` 历史 Changelog）全量合并入 `feat/veeco-v0.5.0`，保持桌面核心组版本 `0.5.0`。
2. **`Orchestrator (Carbon/Neon/Argon)` 秘书意图轻通道 `28s` 超时根治**：实盘追踪定位用户在输入栏选中 `Orchestrator (Carbon)`（`gemini-pro-orchestrator`）时，`_rebase_cli_low_model` 未识别无 `-high` 后缀的 `orchestrator` 型号且 `acp_client` 无法对其降级 `thought_level=low`，导致 `28s` 秘书 JSON 意图轻通道跑满重度推理预算触发 `timeout`（回退显示 `"暂时无法连接所选模型，请稍后重试。"`）。在 `workbench/line_routing.py` 与 `workbench/acp_client.py` 中将 `gemini-pro-orchestrator*` 在 `no_tools=True` 轻通道自动映射至对应 `-low` 同系快模型（`gemini-4-carbon-low` / `gemini-4-neon-low`，实测由 `>28s` 超时降至 `~8–9s`），同时下发后台正式任务时原样保留用户选定的 `gemini-pro-orchestrator` 执行模型。
