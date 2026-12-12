# 2026-12-10 · Vixi 无感内省脉冲调度内核、12 种 Agent 模式融合与 A2UI 定制微视图

## 背景与根因

- **原问题**：用户在秘书自由对话询问全局只读状态（如「我现在的目标进行什么情况了，今天需要做什么？」）且输入框绑定 CLI 引擎（如 `Antigravity` / `Codex`）时，前端 `isBotBriefingQuery` 未覆盖目标/风险/项目盘点语义，且 `selectedAgentNeedsTask` / `isBotFallbackToTask` 强制将输入转入 `dispatchNewSessionTask`：先阻塞在 `/api/line/route-preview` 冷启动 CLI 猜项目（`正在确认最合适的处理方式 ... 9s+`），再创建项目任务下发重型工程 Prompt，不仅耗时 25s+ 还污染右侧事项列表；同时 Vixi 消息卡片白名单硬截断了 `A2UI 1.0` 组件，无法呈现按问题类型定制的交互视图。
- **架构原则**：**内置于调度内核、对用户完全无感**（零内部调度术语外露、零新增模式配置负担），解耦「第一层总秘书毫秒级内省直答」与「后台工位重任务派发」。

## 关键实现

1. **内置无感脉冲调度内核（`workbench/secretary_pulse.py`、`workbench/agent_core.py`、`workbench/line_routing.py`、`static/app.js`）**
   - **前置路由与防误拦否决门（Routing + Hard Veto Guards）**：在 `/api/line/route-preview` 与建任务之前增设进程内 `L-1` 工作台内省快通道（覆盖 `goals` 目标风险、`today` 今日行动、`projects` 多项目未开始/进行中盘点、`deliverables` 近期交付速查），同时通过代码修改/立项/定时/策略变更/附件硬否决门确保真实研发交办与立项提案 100% 正常派发；`line_routing.py` 同步增加 0ms 内省短路兜底，彻底杜绝冷启动 CLI 猜项目。
   - **工位绑定解耦、`light_qa` 纯对话快通道与 120ms 防闪屏**：
     - 输入框右下角选定的 CLI 引擎明确界定为「确需派工时的执行工位」，不再劫持 Vixi 的内省速查与轻问答；
     - 扩充前后端口语化内省覆盖（无主语「有什么风险/卡点/最近有什么进展」、双向语序「未开始的任务有哪些 / 进行中的任务有哪些 / 现在手头还有多少事没做完」，并用 `进度(?!条)` 防误拦 UI 改动）；
     - 打通纯对话轻问答 `light_qa`（概念解释、技术问答、引用含「发版/接口」字样的纯文案润色/翻译）：已配置直连 API 模型时优先走零工具低延迟直连对话，纯 CLI 环境下自动复用单轮无工具低思考开销 CLI/ACP 通道（`run_cli_light_qa_turn`），不调 `/api/line/route-preview`、不绑项目、不建后台任务，并在回复下方提供一键 `[转为项目任务深入执行 ↗]` 按需升档入口；
     - `sendAgentMessage` 对瞬时脉冲查询启用 `120ms` 延迟挂载思考骨架屏，毫秒级返回零闪烁。
   - **多源并发容错采集、零 Token 反思守卫与记忆写入门控（Parallelization + Reflection + Memory Gate + Bounded ReAct）**：
     - 并发容错组装目标树状态、事项队列与项目雷达，单源空值或异常不阻塞其余卡片；
     - 输出前执行 `< 1ms` 组织线隔离校验（主 Vixi 跨全线聚合、单线子 Bot 如 `Tiki` 物理锁死 `member.line` 防串线）与内部术语剥离；
     - 瞬态状态快照标记 `ephemeral_pulse=True`，跳过 `bot_group.record_turn_context_sync()` 持久化记忆回写，防止瞬时待办计数污染长期 `P0/P1` 记忆；
     - `ScopedToolbox`（`workbench/mcp_server.py`）补齐只读 `list_goals` 与 `get_today_focus`，并在 `agent_core.py` 工具循环内置重复只读调用幂等缓存收敛护栏（Bounded ReAct Guard）。
2. **三类定制 `A2UI 1.0` 微视图卡片与原地一键闭环（`workbench/a2ui.py`、`static/a2ui.js`、`static/bot.js`、`static/app.css`）**
   - 放开 `_renderBotMsgCardsHtml()` 接入 `A2UI_CATALOG`，新增严格符合 CSP（零内联 `style=""`，通过 `syncBotGoalsDom` DOM API 同步进度条与时间刻度）的三类微视图：
     - `veeco.goal_pulse`：按 **风险/受阻 → 待验收 → 进行中 → 未开始（0% 待启动）** 排序（默认排除已达成目标防流水账），内置进度 vs 时间消耗双维刻度条，提供原地 `[启动首节点]`、`[验收]` / `[验收达成]`、`[排查卡点 ↗]` 及底部按需升档工位任务入口；
     - `veeco.today_agenda`：按 **需清障 → 待验收/拍板 → 待启动/进行中** 三段排优，支持气泡内一键 `[验收通过]` 与 `[立即启动]`（遵循 `VEECO-PROD-001` 手动点击与 `revision` 幂等）；
     - `veeco.project_radar`：按项目展示风险、推进中与含未开始目标/待确认草案的项目，支持一键聚焦对应工作线或直开目标树。

## 验证证据

- **内核与回归单测**：新增 `tests/test_secretary_pulse_kernel.py`（覆盖 19 条正反向内省与口语化意图矩阵、13 条 `light_qa` 纯对话与直连/CLI 双通道优先级断言、风险优先排序、多 Bot `Tiki`/`Vixi` 组织线强隔离、路由 0ms 短路禁拉起 CLI、瞬态查询不污染共享记忆、有界 ReAct 重复工具调用缓存收敛），连同 `test_bot_hub`、`test_agent_core`、`test_a2ui_protocol`、`test_line_routing`、`test_bot_group`、`test_secretary_v4` 共 97 项单测全部通过，并通过 `git archive HEAD` 干净快照隔离导出复验零未提交依赖。
- **隔离 Playwright E2E 与真图视觉自检**：`tests/verify_vixi_pulse_ui.py` 实测真实绑定 `antigravity` CLI 引擎下连续发送复合脉冲提问、多项目盘点、无主语口语风险查询（「目前有什么风险或者卡点？」）与纯轻问答/文案润色（「解释一下什么是 MCP 协议？」、「帮我润色一下这句话：下周二发版」），全程零 `/api/line/route-preview` 请求、零新建后台任务，浏览器端到端渲染 `13.0ms–102.0ms`，内容与输入卡对齐误差 `0.0px`，桌面亮色、暗色高对比悬停与 `390×844` 窄屏真图复核零裁切、零裸 `<select>`、零 CSP 报错。
- **全仓门禁**：`bash scripts/verify.sh --ci` 通过。
