# Changelog

All notable changes to **Veeco** are documented in this file.

---

## [v0.7.2] - 2026-12-28

### Highlights (English)

- **Reliable rework and review:** Completed tasks rejected for further work now wait for an actual instruction and start a genuine new round with preserved history and acceptance criteria. Recover eligible legacy terminal-stage queues without replaying old delivery; never silently switch to an unavailable or non-independent review engine.
- **Cross-device artifact delivery:** Markdown previews and audio playback now resolve the original device, including seekable WAV playback and downloads. Preserve the last good result on transient errors, reject inaccessible or altered historical artifacts, and show distinct stale, timeout and permission states.
- **Reliable task interactions:** Isolate send receipts by source and task; avoid duplicate dispatch and preserve unsent text. Version acceptance changes and exclude superseded records from misleading progress. Notifications retain their source device, task and revision.

### 更新摘要（简体中文）

- **返工与验收可靠性**：已交付任务打回后等待实际返工要求，再开启真实新回合，保留历史、原验收要求与产物。安全接续具有有效已交付回执和排队要求的旧版卡死任务；验收引擎不可用时不静默改派。
- **双端产物交付**：Markdown 可直接预览，支持 WAV 等音频播放和进度跳转，下载固定在原设备；历史产物不匹配校验时明确拒绝，区分超时、权限和缓存过期，刷新失败保留最近有效结果。
- **交互与通知**：按来源及任务隔离发送回执，防止重复提交并保留未发送文字；验收条件版本化，已被替代记录不再误导进度；通知定位到原设备、任务及版本。

---

## [v0.7.1] - 2026-12-26

### Highlights (English)

- **macOS window controls & fullscreen sync**: Fixed missing red/yellow/green traffic-light buttons in normal macOS windows by removing `titleBarOverlay` on macOS and calibrating button visibility and placement before first show, on minimize/hide restore, and across Simple and native Spaces fullscreen transitions (compatible with macOS Tahoe and earlier). Top-bar drag exclusions and `⌘W` close-before-hide behavior remain unchanged.
- **Provider error guidance & review-only recovery**: Separated provider API failures (including HTTP 426 client-version-outdated and HTTP 421 subscription-expired errors) from malformed acceptance JSON across execution and review stages. Veeco now stops blind auto-retries, never silently fails over to paid external APIs, and shows sanitized guidance (redacting request IDs, tokens, URLs, and local paths). Tasks blocked in review can now **Retry review only** or switch to another ready local CLI engine while keeping prior stage outputs and enforcing the independent-reviewer check.

- **Explicit offline sandbox and controlled-read-only boundary**: Clarified that offline analysis does not actively read the host or live Gateway. Requests for a separate controlled-read-only mode are rejected until a verified scoped tool bridge is available; no fallback to full permissions. Native sandbox stages do not mount host workspace/Cua/MCP tools. Actual controlled CLI/Gateway reads remain unavailable.
- **ACP recovery and safe single-run stop**: Empty-text and timed-out ACP turns report bounded event counts and fixed diagnostic categories, preserve stage artifacts and require explicit recovery rather than blind retries. A blocked execution node can be requeued with a ready local engine while preserving its stage plan and reviewer. Historical scheduled runs can be stopped via their own task action, without deleting artifacts or changing the schedule.

### 更新摘要（简体中文）

- **macOS 窗口红黄绿按钮与全屏状态同步**：修复 macOS 普通窗口左上角红黄绿控制按钮缺失的问题（停用 macOS 上的 `titleBarOverlay`），在窗口首次展示前、最小化/隐藏恢复以及无框全屏与系统原生全屏切换时同步校准按钮显隐与位置，兼容 macOS Tahoe 及更早版本。顶栏拖拽避让与 `⌘W` 关闭隐藏操作保持不变。
- **服务商接口错误识别与仅重试验收**：在执行与独立验收阶段将 HTTP 426（客户端版本过旧）、HTTP 421（订阅或套餐已到期）等提供方接口错误与真实的验收 JSON 格式错误区分开，停止无效自动重试，且绝不静默切换至额外付费 API；错误提示自动脱敏（不回显请求 ID、密钥、内部地址或个人路径）。卡在验收节点的任务现支持点击「仅重试验收」，或直接改用本机其他已就绪引擎重新验收，完整保留上一阶段产物并继续执行独立验收门禁（自动避开上一阶段执行引擎）。


- **离线沙盒与受控只读边界**：明确离线分析不能主动读取本机与 Gateway 实时数据。未建立可信限定工具桥时，拒绝独立的受控只读请求并禁止静默退化为完全授权；Native 沙盒不挂载宿主工作区、Cua、MCP 工具。实际 CLI/Gateway 受控读取仍未启用。
- **ACP 原节点恢复与安全停止单次运行**：空正文与执行超时提供限定的事件计数和固定诊断类别、保留阶段产物并等待人工恢复，不盲重试。非验收受阻节点可用其他已就绪本地引擎仅恢复当前节点，保留阶段计划与验收人。定时任务的历史运行可通过其独立任务动作停止，不删除产物、不更改定时计划。
---

## [v0.7.0] - 2026-12-20

### Highlights (English)

- **Speed, parallel Goal DAG worktrees & failover**: Moved `intent_memory.reflect()` off HTTP via a snapshot-verified async executor; added opt-in Anthropic rolling `cache_control` (`<=4` breakpoints), `native_agent.py` Head(35%)/Tail(65%) truncation and parallel read-only tools, sibling Git worktree isolation (`goal_worktrees.py`, `max_parallel_milestones=3`, merged before downstream dispatch), zero-I/O engine cooldown failover (`MAX_STAGE_FAILOVERS=2`), 6s push coalescing, and schedule misfire skip / 3-strike auto-pause.
- **Anti-context-rot intelligence, subagent inspector & evaluation**: Added 5-section `semantic_compaction.py` (70% background pre-gen, `meta: thread_compact:<tid>` watermarks preserving legacy prefix), shared cross-engine tools (`veeco_crop_zoom`, `veeco_consult_advisor`, `veeco_read_skill`), `subagent_inspector.py` progress inspector, upgraded `goal_evaluator.py` (`stop_on_proxy_violation`, `repro_test`, diff hunks, `409` human-verdict preservation), and `:memory:` FTS5 + CJK bigram recall.
- **Full-screen Live Stage, VideoToolbox H.264 & Pilot safety**: Added native macOS `ScreenCaptureKit` + VideoToolbox H.264 streaming (`macos_screen_helper.swift`, `--stdin` JSON), zero-restart `SCStream` hot-switch, full-screen Spaces window discovery, GOP-aware priority relay (`0x03` droppable frames, Cloud Relay v2), AIMD rate control, resident PiP with iPad-style touch/tactile trackpad/live-typing and 10/20/30 FPS modes, Brain-1 fast router with hands-free voice barge-in and silence auto-send, Pilot engine picker/failover and `cua-driver` fallback, plus Tier 1 physical HID tap, Esc emergency stop, and modifier failsafe (`local_yield` defaults off).
- **Native iroh QUIC P2P & cross-platform alignment**: Integrated `p2p/` Rust sidecar, `workbench/p2p_tunnel.py`, and iOS `VeecoP2PBridge.swift` with TUN fake-IP filtering and diagnostics (optional at runtime when sidecar binary is absent). Aligned desktop, iOS, Android, and Chrome extension display versions to `0.7.0` (store build numbers preserved) and resolved independent `open-code-review` P0/P1 findings.

### 更新摘要（简体中文）

- **提速、并行专项工作树与 failover**：`intent_memory.reflect()` 异步化（快照复核）；支持 Anthropic 滚动 `cache_control`（`<=4` 断点）；`native_agent.py` 首尾 35%/65% 截断与只读工具并行；并行里程碑隔离工作树（`goal_worktrees.py`，`max_parallel_milestones=3`，合入后再派下游）；零 I/O 引擎冷却与自动 failover（`MAX_STAGE_FAILOVERS=2`）；6s 通知合并与定时任务逾期跳过/连续失败 3 次暂停。
- **抗上下文腐烂、子代理检查与实证验收**：五段式 `semantic_compaction.py`（70% 预生成，`meta: thread_compact:<tid>` 水位保留旧前缀）；跨引擎工具 `veeco_crop_zoom`、`veeco_consult_advisor`、`veeco_read_skill`；新增 `subagent_inspector.py` 进度检查；`goal_evaluator.py` 落实 `stop_on_proxy_violation`、`repro_test`、diff hunks 与 `409` 人工裁决保留；内存态 FTS5 + 中文双字召回。
- **全屏 Live Stage、H.264 推流与 Pilot 安全**：原生 macOS `ScreenCaptureKit` + VideoToolbox H.264（`macos_screen_helper.swift`，`--stdin` 传参）、零重启 `SCStream` 热切、全屏 Space 窗口发现、GOP 优先级中继（`0x03` 可丢帧，Cloud Relay v2）、AIMD 控速、常驻画中画与触控/触感板/实时键入及 10/20/30 FPS；Brain-1 快路由、免提语音打断与静音自动发送；Pilot 引擎选择/failover 与 `cua-driver` 回退；Tier 1 物理 HID 监听、Esc 急停与修饰键复位（`local_yield` 默认关闭）。
- **原生 iroh QUIC P2P 与跨端对齐**：接入 `p2p/` Rust 侧车、`workbench/p2p_tunnel.py` 与 iOS `VeecoP2PBridge.swift`（过滤 TUN 假 IP、含诊断信息，缺少二进制时自动降级不影响中继）。桌面、iOS、Android 与 Chrome 扩展显示版本统一对齐 `0.7.0`（保留构建号），清零独立 `open-code-review` P0/P1 问题。

---

## [v0.6.2] - 2026-12-18

### Highlights (English)

- **Host-managed task daemons & background tray**: Added SQLite-backed `task_daemons` registry, REST APIs, and MCP tools (`veeco_start_daemon`, `veeco_list_daemons`, `veeco_stop_daemon`, `veeco_restart_daemon`) with restart policies, log rotation, crash alerts, archive guards, running daemon badges, detail log modals, a collapsible background tasks tray, and borderless inline stop/restart controls across desktop task rows.
- **Mobile task deletion & quick-action feedback**: iOS and Android now apply immediate optimistic removal with collapse transitions, rollback protection (`pendingDeletedTaskIDs`), haptics, instant detail-screen dismissal, and lightweight `light: true` delete/pin API responses (moving artifact directory cleanup out of SQLite transactions).
- **Mobile video upload acceleration**: Added VideoToolbox hardware H.264 transcoding (`<=1280px`, `<=30fps`) and dedicated file-streaming uploads with per-stage progress indicators on iOS, streaming upload staging outside SQLite transactions with background keyframe prewarming on the backend, chunked POST forwarding in `gateway_proxy`, and `256KB` chunks + `4MB` high-water buffer + 32-bit XOR WebSocket unmasking in the Relay stack.

### 更新摘要（简体中文）

- **常驻后台任务托管与控制托盘**：新增宿主托管的 `task_daemons` 注册表、REST API 与 MCP 工具（`veeco_start_daemon` / `veeco_list_daemons` / `veeco_stop_daemon` / `veeco_restart_daemon`），支持自动重启策略、日志轮转、崩溃告警与归档防误杀；桌面端同步上线运行态徽章、详情日志弹窗、后台运行托盘以及高对比无边框行内停止/重启按钮。
- **移动端删除与快捷操作即时反馈**：iOS 与 Android 删除、置顶、归档改为乐观更新并配退场动画、触觉反馈、详情页秒退与失败原位回滚（`pendingDeletedTaskIDs` 防轮询闪回）；后端 `/api/item/delete` 与 `/api/pin` 支持 `light: true` 跳过全量快照，并将产物清理移至 SQLite 事务提交后执行。
- **手机端视频上传全链路提速**：iOS 新增 VideoToolbox 硬件 H.264 压缩（最高边 `1280px`、`<=30fps`）、独立文件流式上传会话与分段进度条；后端改为事务外流式写盘抽封面并异步预热关键帧，`gateway_proxy` 大包分块直转，Relay 隧道升级为 `256KB` 分片、`4MB` 高水位与 32 位整字 XOR 解掩码。

---

## [v0.6.1] - 2026-12-18

### Highlights (English)

- **Secretary multimodal vision & recent-turn image carry-forward**: Current-turn images and recent-turn screenshots (up to 2 recent user turns within 15 minutes) are now passed directly to vision-capable CLI and provider-direct models alongside `has_image` telemetry and `recent_history` indicators, without leaking prior screenshots into unrelated task drafts.
- **Secretary adaptive routing & latency**: Added semantic `L1`/`L2`/`L3` adaptive task stage tiering, enabled `fast_text` CLI routing for compatible Antigravity Gemini models, skipped Guardian overhead on pure read-only OCR tools, and relaxed harness turn timeouts.
- **Remote preview, schedules & goal tracking**: Chat attachments, lightboxes, and artifact previews now resolve URLs via `peerAssetUrl` when viewing remote peers; schedule-triggered tasks link directly to their parent goal and appear in the goal panel, while milestone dispatch reuses live candidates and ignores repeat completions.
- **Project picker & discovery**: Added a direct new/import project action to the Bot workline picker, unified external project recency timestamps, and raised external project discovery limits.
- **Release governance**: Added `@Dingyi-Lai` to release-related paths in `.github/CODEOWNERS` and aligned follow-up hint tests with L2 review stages.

### 更新摘要（简体中文）

- **秘书多模态看图与跨轮截图延续**：将当前轮图片及近期轮次截图（最近 2 轮用户消息且 15 分钟内）直接透传给支持视觉的 CLI 与直连模型，补齐 `has_image` 埋点与 `recent_history` 图片标记，并隔离历史图片避免串入新任务草案。
- **秘书语义分级与响应提速**：引入 `L1`/`L2`/`L3` 语义自适应阶段分级，为兼容的 Antigravity Gemini 模型启用 CLI `fast_text` 路由，跳过纯只读 OCR 工具的 Guardian 额外开销，并放宽单轮超时上限。
- **远端预览、定时任务与专项联动**：查看远端节点时对话附件、灯箱与产出物预览统一走 `peerAssetUrl` 代理；定时触发任务自动关联所属专项并在专项面板展示，里程碑派发复用活跃草案并忽略重复完成信号。
- **项目选择器与自动发现**：Bot 项目线选择器新增「新建/导入项目」入口，统一外部项目最近活跃时间戳并提高发现数量上限。
- **发版协作治理**：在 `.github/CODEOWNERS` 发版相关路径补充 `@Dingyi-Lai`，并将后续提示单测对齐 L2 双步验收阶段流转。

---

## [v0.6.0] - 2026-12-17

### Highlights (English)

- **Goal canvas and staged execution**: Start a goal plan from a message or image with Vixi, inspect and edit task handoffs on a 2D columnar canvas, review stage details in a side panel, and run isolated trial checks before launching. Plans now scale up to 200 nodes with automatic DAG repair, readiness checks, per-node batch and daily-window runs (with cross-batch deduplication), redo/rework, and weekly repetition. Goal discussions support rich text and read-only A2UI cards, while existing tree goals keep their workflow.
- **Native harness runtime and verification**: Replaced single-shot JSON planning with a native tool-grounded harness kernel featuring multi-CLI action parity, parallel verification, and SHA-256 invalidation so only affected steps are re-reviewed. Added OpenCode v2 CLI discovery and probes, plus inline DeepSeek DSML tool-call parsing and `max_tokens` clamping.
- **Approval modes and immediate task steer**: Auto-start now follows the chosen approval mode (`turbo`, `sandbox`, or `review`), with a compact synchronized picker directly in the Bot composer and Settings. Follow-up instructions sent to a running task steer immediately by default using lease-safe cancellation and stage preservation; prefix with `/queue` to wait for the current turn.
- **Multimodal routing and multi-turn recall**: Added Claude multimodal vision support in routing and removed the 2–3 image truncation caps across routing and OCR layers (bounded by the normal attachment limit). Added multi-project draft batches, context task continuation, and 10-turn choice offer recall with distance-aware reconfirmation.
- **Reliability, pairing, and desktop/mobile polish**: Drag the desktop notch island horizontally along the top screen edge with a persisted offset and tray menu reset. Deduplicated paired sessions with repeat-submit guards and cleanup modes, synced the matter graph on task updates and confirmations, and moved the running indicator onto individual task rows. Updated the iOS board with grouped rounded cards, full-card left swipe, and an aligned chat composer, and synced Android with immediate-steer/queue behavior.
- **Cross-platform version alignment**: Display versions across desktop, iOS, Android, and the Chrome extension are aligned to `0.6.0` (store build numbers are preserved). GitHub Release publishes the macOS (Apple Silicon and Intel) and Linux desktop installers.

### 更新摘要（简体中文）

- **专项画布与按批/周期执行**：支持通过首条消息或图片直接与 Vixi 起草专项，在二维列式画布上查看与编辑任务交接依赖、在侧边栏核对阶段详情，并在正式启动前进行隔离试跑与就绪检查。支持扩展至 200 个节点与 DAG 自动修复，新增单节点按批执行与每日汇总窗口（含跨批去重台账）、重做/返工及每周重复。专项讨论支持富文本与只读 A2UI 卡片，既有树图专项保留原流程。
- **原生 Harness 内核与并行验收**：引入基于工具调用的原生 Harness 内核，支持多 CLI 动作协议对等、并行验收与 SHA-256 增量失效（仅复核受影响步骤）。新增 OpenCode v2 CLI 自动发现与探测，补齐 DeepSeek 内联 DSML 工具调用解析与 `max_tokens` 钳制。
- **审批模式直启与默认立即插队**：任务自动启动改为按所选审批模式执行（支持「自动推进 / 沙盒 / 逐项确认」），并在 Bot 输入框与设置页提供双向同步的紧凑切换器。向运行中任务追加指令默认立即插队注入（带租约安全取消与阶段保留）；如需等待当前轮完成，使用 `/queue` 显式排队。
- **多模态路由与跨轮记忆**：路由层补齐 Claude 多模态看图，并移除路由与 OCR 层的 2–3 张图片数量截断上限（仍受常规附件上限约束）。支持多项目批量草案、上下文任务续接与 10 轮选项提议召回（按轮次距离重新确认）。
- **稳定性、配对与桌面/移动端优化**：桌面端顶部灵动岛支持沿屏幕上边缘水平拖拽并持久化偏移位置，可通过托盘菜单一键重置。配对会话新增去重、防重复提交与清理模式；任务更新、回答提问和确认计划时同步更新事项图谱；运行中加载图标移至具体任务行。iOS 看板升级为分组圆角卡片、整卡左滑操作与对齐输入框，Android 同步支持立即插队与排队控制。
- **跨端版本对齐**：桌面端、iOS、Android 与 Chrome 扩展显示版本统一对齐至 `0.6.0`（保留各商店构建号）。本次 GitHub Release 继续发布 macOS（Apple Silicon / Intel）与 Linux 桌面安装包。

---

## [v0.5.5] - 2026-12-15

### Highlights (English)

- Fixed repeated update prompts after installing Veeco. On startup, the desktop app checks the running backend and switches to the bundled version when idle. If a task or publication is in progress, let it finish and choose Retry.
- On Mac, open the disk image, quit Veeco with ⌘Q, replace the copy in Applications, then reopen it from Applications. No computer restart is needed.

### 更新摘要（简体中文）

- 修复安装新版后仍提示升级的问题。桌面端启动时会核对正在运行的后台，空闲时自动切换到随包版本。若有任务正在执行或发布，等完成后点「重试」即可。
- Mac 用户请打开安装包，按 ⌘Q 退出 Veeco，将新版拖入「应用程序」并替换旧版，再从「应用程序」打开。无需重启电脑。

---

## [v0.5.4] - 2026-12-15

### Highlights (English)

- English interface preview for the main workbench, task status and review controls, the mobile web board, browser annotations and the Electron desktop pet. Choose English under Settings, Appearance. Project names and conversation content remain in their original language.
- New mobile relay connections on a fresh desktop default to CN. Existing installations keep their previous relay. Choose CN, US or a self-hosted relay in Pair phone, then scan the new QR code after switching regions.
- Fixed two delays when connecting a phone. Simultaneous startup requests now share one node identity, and switching regions interrupts the old connection immediately.

### 更新摘要（简体中文）

- 扩展英语界面预览，覆盖工作台常用操作、任务状态与审批、手机网页看板、浏览器批注和 Electron 桌宠。在设置的「外观与界面」里切换，项目名称与对话内容保留原文。
- 新安装的桌面端默认使用 CN 中继。已有配置保留原线路。在「连接手机端」的「中继设置」中可选 CN、US 或自托管，切换后用手机重新扫码即可。
- 修复首次启动时多个请求同时创建节点导致的连接失败，以及切换区域时长时间等待旧连接退出的问题。

---

## [v0.5.3] - 2026-12-15

### Highlights (English)

- Routine low-risk tasks now auto-start by default in Bot conversations, and clear single-turn confirmations authorize one verified operation immediately while keeping a global setting to switch back to manual confirmation for all tasks. Executor follow-up answers stay bound to the original task and resume in the same stage without losing scope.
- Vixi routes text and image turns through lightweight models for faster replies while keeping the selected execution model or CLI intact, warms a single chat router cleanly at startup, and improves project-aware routing across independent requests, side conversations, and host-UI screenshots.
- Bot conversations can now refine the same verified draft across turns, recall completed work with background evidence on the original task, and run direct read-only project inspection from clear single-project screenshots.
- The right task panel keeps rows uncluttered by revealing project tags and actions on hover, removes duplicate dividers between pinned and completed groups, unifies background monitor status with structured progress details, gates the Git branch footbar to relevant tasks with clearer workspace wording, and sharpens hover and focus contrast on inline draft confirmation.

### 更新摘要（简体中文）

- Bot 对话默认开启常规低风险任务自动启动，本轮明确交办可直接一次性授权执行；用户仍可随时在全局规则中切回全部手动确认。执行过程中回答提问会继续绑定原任务并在原阶段恢复执行，不丢失原始范围与授权边界。
- Vixi 启用轻量化文本与视觉路由以加快首轮响应，同时完整保留所选执行模型或 CLI 通道；优化启动时单路对话路由预热与 ACP 进程复用，提升独立插话、跨支线对话的项目感知路由准确度，并支持宿主界面截图归属识别与明确单项目截图的只读直查。
- 对话支持跨轮持续精修同一份已核验的任务草案，并在回溯同类事项时在原任务上展示后台进度与核验依据。
- 优化右侧任务栏与工作区细节：任务行精简排版、悬停显示项目标签与操作，合并置顶与已完成分组间的重复分割线，统一异步监控任务分支与运行态及结构化进度弹窗，按任务场景展示底部 Git 分支栏并优化工作区文案，提升内联草案确认按钮悬停与聚焦对比度。

---

## [v0.5.2] - 2026-12-14

### Highlights (English)

- Vixi gives requests with screenshots or attachments more time to finish. Text-only requests keep the same time limits.
- After a timeout, Veeco can reuse a warmed-up ACP process once the previous request has stopped and its session has closed. Late events and permission requests from another session are rejected.
- Vixi now distinguishes a response timeout from a connection failure or a missing model selection.

### 更新摘要（简体中文）

- 给 Vixi 发送截图或附件时，模型有更长的处理时间，减少多图请求超时。纯文本请求的时限保持不变。
- 请求超时后，Veeco 在确认上一次请求已停止、会话已关闭后，可复用已启动的 ACP 进程，减少重试等待。来自其他会话的迟到事件和权限请求会被拦截。
- Vixi 现在会分别提示模型响应超时、连接失败或尚未选择模型。

---

## [v0.5.1] - 2026-12-14

### Highlights (English)

- In the current Bot view, a Bot linked to a project now shows only its own tasks in that project. Switch to All Bots to see all accessible projects without changing the binding. The project menu and task counts refresh together.
- The Tasks, Goals and Recent Tasks tabs stay on one line even when the side panel is narrowed to 220 pixels.
- Bot chats and task details now share the same message bubbles and input layout. The toolbar stays below the text as you type, and messages remain readable at the edges of the chat and in the Codex theme.

### 更新摘要（简体中文）

- 选择「仅当前 Bot」时，已绑定项目的子 Bot 只显示自己在该项目中的任务。切换到「全部 Bot」可查看所有可见项目，原有绑定不变。项目菜单和待办数同步刷新。
- 右栏缩到 220 像素时，「任务」「专项」「最近任务」仍保持单行显示。
- Bot 对话与任务详情统一了消息气泡和输入框布局。输入时工具栏固定在文字下方，改善了首尾消息和 Codex 主题下的文字可读性。

---

## [v0.5.0] - 2026-12-14

### Highlights (English)

- Pair two computers to check tasks, follow progress and respond to decisions from either one. Share selected project lines with a colleague. The mobile board can switch hosts and collect pending decisions across computers.
- When a site needs sign-in, choose whether to continue in the isolated browser or grant the browser bridge access to that domain for this task or project line.
- Discuss a goal with Vixi before starting work. Edit milestones and dependencies as plans change and review risk alerts during execution.
- Vixi keeps drafts separate when you switch Bots and uses screenshots and recent messages to identify the project. Review the draft and click to start it directly in chat. Changing projects invalidates the previous confirmation button.
- Pinned tasks keep their running indicators. Shorter titles make the list easier to scan, and task details show the full request. Background work can show progress after the main result arrives.

### 更新摘要（简体中文）

- 两台电脑配对后，可互看任务进度、处理待拍板事项，也能只向同事开放指定项目。手机看板可切换电脑，集中查看多台电脑上的待拍板事项。
- 网站需要登录时，可继续使用隔离浏览器，或通过扩展授权使用本机登录态。授权可仅限本次任务，也可在当前工作线记住该域名。
- 发起专项时可先和 Vixi 讨论方案，再启动执行。过程中可调整里程碑和依赖关系，查看风险提醒。
- 切换 Bot 时分别保留草稿。Vixi 结合多张截图和前文识别项目，可直接在会话中核对草稿并点击「确认启动」。改派项目后，旧版确认按钮失效。
- 置顶任务保留运行标记，列表显示简短标题，详情可看完整要求。主结果交付后，仍在运行的后台任务可继续显示进度。

---

## [v0.4.1] - 2026-12-13

### Highlights (English)

- Vixi keeps related messages and screenshots together when you send them in quick succession. It can pick up a previous topic and asks which option you meant when several are still open.
- Repeated requests can lead back to an existing task and its current status. Asking for a fresh run creates a new draft for you to confirm.
- Routine development tasks use fewer stages. Goal milestones now show the acceptance criteria and the evidence needed for review. Marking a task complete no longer closes a goal while required checks are pending.
- Open Bot habits from Settings. Manage the current Bot’s habits and global rules separately in All Settings.
- On the mobile web board, swipe left to reveal task actions. The actions stay with the same task after a refresh. Swipe right from Bot to return to the board.

### 更新摘要（简体中文）

- 连续发送的说明和截图能一起用于起草任务。切回先前话题时，Vixi 会接续上下文。若有多个方案待选，会先问清你的选择。
- 重复提出同一需求时，Vixi 可找回已有任务并显示当前进度。明确要求重跑时，会新建草稿，等你确认后再启动。
- 常规开发任务减少不必要的阶段。专项里程碑会列出验收标准和需要提交的证据。必达项仍待核验时，标记单个任务完成不会提前结束专项。
- 从设置菜单进入「Bot 习惯」，也可在「全部设置」中分别管理当前 Bot 的习惯和全局规则。
- 手机网页版看板支持左滑展开任务操作，刷新后仍对应原任务。在 Bot 首页右滑即可返回看板。

---

## [v0.4.0] - 2026-12-13

### Highlights (English)

- Type `/goal` in Vixi to start a project proposal. Describe the outcome in one sentence, review the suggested milestones and acceptance criteria, then confirm before work starts.
- Review results against code changes, saved files and supported project checks. You can approve each criterion or send it back for rework. Automatic retries stop at the configured limit and ask for a decision.
- Vixi answers questions about using Veeco directly. Task drafts can include a concrete acceptance criterion, and local CLI tools can help break down goals.
- The mobile board opens with a grouped overview, project switcher and compact search. On-demand thumbnails reduce data transfer while browsing images.

### 更新摘要（简体中文）

- 在 Vixi 输入 `/goal` 或 `/goal 一句话目标` 即可起草专项。核对阶段计划和验收标准后，手动确认启动。
- 新增「验收」清单，可按代码改动、交付文件和项目检查结果逐项确认或打回。自动推进模式下，补做达到上限或连续失败时会暂停，等你决定。
- Vixi 可直接回答 Veeco 使用问题，单任务草稿支持写明验收标准，本地 CLI 也能参与专项拆解。
- 移动看板默认显示分组总览，支持切换项目和快速搜索。浏览图片时按需加载缩略图，减少传输量。

---

## [v0.3.1] - 2026-12-13

### Highlights (English)

- Bot now distinguishes conversation, project inspection and task requests more reliably. Follow-ups keep the confirmed project, and image requests pass attachments to Codex.
- Review and correct what Bot learns from your feedback. Quick actions leave unsent drafts and references intact.
- Independent tasks can start in parallel. Task details and follow-up suggestions spend less time waiting for database writes, and the scheduler recovers stalled work after a lease expires.
- Mobile sync transfers less data. Relay pairing checks node addresses earlier and gives clearer guidance when a connection needs to be set up again.

### 更新摘要（简体中文）

- Bot 更准确地区分闲聊、项目排查和任务请求。追问沿用已确认的项目，发给 Codex 的图片会随请求一起传递。
- 可查看并纠正 Bot 从反馈中学到的内容。点击快捷操作时保留尚未发送的草稿和引用。
- 独立任务可并行调度。打开任务详情、加载追问建议时减少数据库写入等待，调度器可在执行租约过期后恢复停滞任务。
- 移动端同步的数据量更小。中继配对提前校验节点地址，需要重新连接时提供更清晰的指引。

---

## [v0.3.0] - 2026-12-12

### Highlights (English)

- Reorder Bots by dragging them in the sidebar. Manage each Bot’s habits from its header, pin tasks, and review recent deliveries together.
- Track weekly goals with dated check-ins. Identify goal-linked tasks in the sidebar and follow delegated work through Feishu cards.
- Discover local CLI tools during onboarding and choose default models per scene. The composer shows which model a running task uses.
- The mobile workbench adds a three-tab board and a full-screen Bot view. Lighter conversation responses, avatar caching and concurrent sync reduce repeat data loading.

### 更新摘要（简体中文）

- 支持拖动调整 Bot 顺序，从顶栏管理各自的习惯。任务可置顶，最近交付与待验收事项可集中查看。
- 周目标支持按日期记录进展，侧栏标出关联目标的任务；团队委派可通过飞书卡片跟进。
- 首次配置可探测本机 CLI，按使用场景设置默认模型，任务运行时可查看实际选用的模型。
- 移动工作台提供三个标签页的看板与全屏 Bot 对话；精简会话响应、缓存头像并并行同步，减少重复加载。

---

## [v0.2.0] - 2026-12-10

### Highlights (English)

- **Secretary workspace and dispatch**: Organize work by project, follow task and DAG progress in one place, and review decisions and deliveries. Project routing and model selection use the active work context.
- **Team collaboration and Feishu**: Added a self-hosted Org Hub, shared work lines, team inquiries, and a Feishu inbox that supports reviewing conversations and source material before replying.
- **Desktop browser and conversations**: The embedded browser keeps tabs scoped to their projects and agent groups. Updated close shortcuts, macOS fullscreen, chat attachments, session search, and task status displays.
- **iOS companion**: Added task collaboration, queue controls, and a live execution detail view.

### 更新摘要（简体中文）

- **秘书工作台与任务调度**：按项目组织任务，在同一处查看任务与 DAG 进度、处理待拍板事项和验收交付。项目路由与模型选择复用当前工作上下文。
- **团队协作与飞书**：新增可自托管的组织 Hub、共享工作线、跨成员询问与飞书收件箱。回复前可核对会话和引用资料。
- **桌面浏览器与会话**：内置浏览器按项目和 Agent 分组隔离标签。更新关闭快捷键、macOS 全屏、会话附件、会话搜索和任务状态显示。
- **iOS 伴侣端**：新增任务协作、队列操作与实时执行详情。

---

## [v0.1.2] - 2026-12-06

### Highlights (English)
- **Self-Healing macOS Electron Notch Pet & Startup Recovery**: Added `ensureNotchWindowReady()`, `powerMonitor` lock/unlock recovery, `render-process-gone` renderer auto-rebuild, cached `lastNotchData` replay on reload, main workbench `loadWorkbench` retry resilience, PID-guarded `writeSharedState` cleanup, and initial frontend-to-Electron notch state reconciliation (`syncInitialNativeNotchState`).
- **Cleaner Left Navigation Rail**: Removed the standalone `#quotaNav` rail button/popover and the green active-dot pseudo-element on `#notchPetToggle`, keeping the sidebar rail clean and minimal in both light and dark themes.
- **iOS Xcode Quick Launcher**: Added `打开iOS工程.command` to open `ios/VeecoMobile/VeecoMobile.xcodeproj` directly on macOS alongside the existing desktop launchers.

### 更新摘要（简体中文）
- **Electron 刘海屏桌宠自愈与启动恢复**：新增 `ensureNotchWindowReady()`、`powerMonitor` 锁屏/解锁恢复、`render-process-gone` 渲染进程崩溃自动重建、`lastNotchData` 缓存回放、主窗口 `loadWorkbench` 容错重试、`writeSharedState` PID 校验防误清共享状态，以及前端首屏拉取状态后向 Electron 宿主对齐桌宠配置（`syncInitialNativeNotchState`）。
- **左侧导航轨精简**：移除独立 `#quotaNav` 配额入口及弹层，去掉 `#notchPetToggle` 激活态绿色圆点，亮/暗主题左侧栏更简洁克制。
- **iOS 工程快捷启动脚本**：新增 `打开iOS工程.command`，支持 macOS 双击直接打开 `ios/VeecoMobile/VeecoMobile.xcodeproj`。

---

## [v0.1.1] - 2026-12-06

### Highlights (English)
- **Multi-Tenant HTTPS Cloud Relay & Auto-Healing LAN TLS**: Added zero-dependency Node.js WSS/HTTPS/SSE relay (`relay/`) and outbound tunnel client (`workbench/relay_client.py`) with persistent LAN root CA, auto-healing LAN HTTPS listener loop, blank-default privacy-masked relay settings, and streamlined single-screen Connect Mobile modal.
- **One-Click Local Model Smart Setup & Skill Dispatch Editor**: Redesigned independent model onboarding with automatic local model discovery (`oMLX`, `Ollama`, `LM Studio`, etc.) plus clean manual fallback, alongside a fullscreen skill-aware dispatch editor (`workbench/smart_routing.py`).
- **Fused Model Cascade & Stardust Effort Slider**: Rebuilt the composer model/effort selector with a zero-jitter two-column cascade, diagonal hover safe-triangle, compact auto-height right column, obsidian-to-supernova multi-tier stardust slider, and neutral footer trigger typography.
- **Real-Time Kinetic Live Traces & Stable Sidebar Patching**: Strictly separated pure thinking, tool execution, step progression, and streaming reply indicators (`VEECO-UI-007`), added keyed in-place sidebar/live-stream patching to eliminate spinner flicker, and enabled empty-send resume in session and office composers.
- **Full-Stack Video Uploads, Desktop Link Routing & Mobile Companions**: Expanded image/video uploads with poster thumbnails and HTTP Range streaming across backend, proxy, Web, iOS, and Android; routed Electron external links to the OS browser with optional right-side embedded pane; fixed iOS bottom scroll bounce, aligned iOS/Android Markdown & vendor brand badges, and added accurate Live Activity run start timing.
- **Default Worktree & Incremental Commit Governance (`veeco-dev-skill`)**: Unified `veeco-skill` into `veeco-dev-skill` and made isolated `git worktree` per new change + atomic per-modification Conventional Commits the default development rule across `AGENTS.md`, `CLAUDE.md`, `docs/研发规范.md`, and `.cursor/rules/veeco-dev.mdc`.

### 更新摘要（简体中文）
- **多租户 HTTPS 云中继与自愈 LAN TLS**：新增零依赖 Node.js 云中继服务端（`relay/`）与桌面端 WSS 隧道客户端（`workbench/relay_client.py`），支持持久化局域网根证书、局域网 HTTPS 自动重连监听、默认留空隐藏官方域名的中继设置，以及极简无滚动「连接手机端」弹窗。
- **本机模型一键智能配置与全屏 Skill 调度编辑器**：重构独立模型配置页，支持本机代理/模型（`oMLX` / `Ollama` / `LM Studio` 等）自动发现与一键接入及手动表单降级，并升级技能感知调度路由与全屏调度 Skill 编辑器。
- **模型级联菜单与思考深度星尘滑块**：重做底部模型与思考深度选择器——零抖动双栏级联 + 对角安全三角防误切 + 右列紧凑自适应高度 + 底部固定全光谱星尘滑块（黑曜石低档至超新星极深档）+ 外部胶囊中性文字色。
- **执行态实时轨迹透明化与侧边栏零闪烁修复**：严格区分「思考中 / 执行中 / 步间推进 / 回复中」语义状态（`VEECO-UI-007`），引入侧边栏与实时流就地键控更新彻底消除轮询重置闪烁，支持输入框留空直接点发送恢复执行。
- **全端视频上传、桌面外链策略与 iOS/Android 体验对齐**：打通 PC/Web/iOS/Android 大图与视频 Range 流式上传预览及首帧封面；Electron 外链默认走系统浏览器并支持右键右侧内置浏览器打开；修复 iOS 滑底反复回弹，补齐双端厂商图标/Markdown 排版与灵动岛真实起跑计时。
- **工程协作规范升级（`veeco-dev-skill`）**：统一 `veeco-skill` 至 `veeco-dev-skill` 唯一真源，默认强制每次新改动独立 `git worktree` 开发 + 逐改小步提交以便快速回溯。

---

## [v0.1.0] - 2026-12-05

First public open-source release under the **MIT License**.

### Highlights (English)
- **Living Pixel Office & macOS Notch Pet**: `24x13` 7-layer real-time Pixel Office (6 shared desks + CEO Suite + 30 built-in skins + image-to-16x16 pixel decor studio) paired with a synchronized macOS Notch Pet that stays above fullscreen apps without stealing focus.
- **Multi-CLI & Multi-Model Orchestration**: Auto-discovers `codex`, `claude`, `agy`, `gemini`, and custom ecosystem CLIs alongside 7 cloud/local model presets (`OpenAI`, `Anthropic`, `Gemini`, `Grok`, `DeepSeek`, `Qwen`, `Custom`) and gateways (`OpenRouter`, `SiliconFlow`, `Volcengine Ark`, `Ollama`, `oMLX`, `LM Studio`), with lossless cross-engine handoff and one-click Skills sync.
- **Isolated Chrome Pool & Mobile Takeover**: Dedicated Chrome slots (`9301–9304`) isolated from personal browsers, plus live desktop/mobile interactive takeover for login/CAPTCHA gates and button-gated human confirmation (`revision`-idempotent).
- **Cross-Platform Clients**: Standalone Electron desktop app (`macOS arm64/x64 .dmg`, `Linux AppImage/deb`), native Swift macOS shell, Linux `systemd --user` launcher, plus SwiftUI iOS (with Dynamic Island Live Activity) and Jetpack Compose Android companions.
- **Software Update Push & Fast Download Pipeline**: Built-in update checker (`ETag` + `latest.json` multi-mirror fallback), concurrent mirror latency probing (`GitHub Direct` + China fast mirrors + custom HTTPS mirror), one-click download with automatic failover & SHA-256 verification, and desktop/titlebar/relay update notifications.
- **Multi-Person Collaboration Framework (`veeco-dev-skill`)**: Clone-default Git hooks (`.githooks`), `scripts/setup-dev.sh`, `scripts/verify.sh` parity with GitHub Actions CI, `CODEOWNERS`, Conventional Commits enforcement, and multi-agent `git worktree` isolation standards.

### 更新摘要（简体中文）
- **活的像素办公室 + macOS 刘海屏桌宠**：`24×13` 7 层像素办公室（6 席工位 + CEO 行政套房 + 30 套皮肤 + DIY 16×16 像素摆件工坊）联动 macOS 刘海屏灵动桌宠，实时同步任务进度与待审批提醒。
- **多 CLI 与大模型聚合调度**：自动识别本机 `codex` / `claude` / `agy` / `gemini` 与生态 CLI，直连 7 大模型预设与主流本地/云端网关，支持跨引擎无损交接（Handoff）与 Skills 一键软链同步。
- **专属隔离浏览器池 + 手机实时接管**：固定运行在独立 Chrome 槽位（`9301–9304`），绝不触碰个人日常浏览器；人工按钮拍板不可绕过。
- **软件更新推送与高速下载链路**：内置 `ETag` + `latest.json` 多镜像更新检测、并发镜像测速优选、一键断点下载 + 自动切换镜像 + SHA-256 校验，以及顶栏胶囊/桌面系统通知/移动推送提醒。
- **多人协作工程体系（`veeco-dev-skill`）**：仓库自带 `.githooks/` 与 `scripts/setup-dev.sh` / `scripts/verify.sh`，实现拉仓默认激活协作规范与本地/CI 双重门禁。
