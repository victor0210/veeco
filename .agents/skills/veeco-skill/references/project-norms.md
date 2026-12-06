# Veeco 项目规范注册表（Project Norms Registry）

本文件是 Veeco 长期持续迭代的**结构化规范清单**。所有跨任务生效的项目约束、踩坑护栏与设计/工程基线均按域编号登记，确保每次迭代有据可查、可验证、可废止。

> 新增、修订或废止条目时，先阅读 [norm-governance.md](norm-governance.md)。

## 编号约定

| 前缀 | 所属域 |
| --- | --- |
| `VEECO-PROD` | 产品定位、业务边界、确认机制与组织线隔离 |
| `VEECO-UI` | Style D 设计规范、组件统一性、对齐与多端体验 |
| `VEECO-ENG` | 后端健壮性、并发、SQLite、CSP、安全与测试底线 |
| `VEECO-DESK` | Electron / macOS / Linux 桌面端封装、托盘、桌宠与启动器 |
| `VEECO-BROW` | 隔离浏览器池、单页扩展桥接与远程受控投屏 |
| `VEECO-WEB` | Veeco 官网（`website/`）视觉体系、目录边界与性能约束 |
| `VEECO-OPS` | 常驻服务、验收证据、文档沉淀与 Git 提交规范 |

状态取值：`active`（现行生效）、`superseded`（已被新条目替代，须标明替代 ID）、`deprecated`（已废止，保留历史原因）。

---

## 1. 产品与业务边界（`VEECO-PROD`）

### `VEECO-PROD-001` · 新任务人工确认与版本幂等
- **状态**：`active`
- **适用范围**：全部任务创建、候选确认、工作流复用与对话派工入口
- **规则**：任何新任务录入必须经用户手动点击确认按钮，聊天正文回复「同意/确认」不可绕过按钮确认；重复确认保持幂等，旧 `revision` 或失效执行者不得覆盖新状态；用户确认后，任务内已授权步骤可自动推进。
- **验证方式**：`workbench/store.py` 事务与 `revision` 校验、`tests/test_workbench.py` 幂等回归。
- **权威出处**：[AGENTS.md](../../../../AGENTS.md)、[产品与技术设计.md](../../../../产品与技术设计.md)

### `VEECO-PROD-002` · 组织线默认隔离与学习边界
- **状态**：`active`
- **适用范围**：任务、附件、知识源、上下文交接、浏览器配置、账号凭证、双向学习
- **规则**：所有业务数据与运行上下文默认按组织线隔离；跨线引用仅限用户显式指定且不传递外发/账号权限；运行中插话排队与跨引擎交接包严格限定在当前组织线内；学习机制不可扩大权限、变更发布目标或弱化验收条件。
- **验证方式**：`tests/test_line_context.py`、`tests/test_knowledge.py`、`tests/test_wave1_usage_queue_handoff.py`。
- **权威出处**：[AGENTS.md](../../../../AGENTS.md)、[docs/双向学习.md](../../../../docs/双向学习.md)、[docs/产品演进路线图.md](../../../../docs/产品演进路线图.md)

### `VEECO-PROD-003` · 商业产品范围与战略不做项
- **状态**：`active`
- **适用范围**：架构选型、功能规划与需求评审
- **规则**：对外统一品牌名为 **Veeco**；优先服务团队中的个人工作台，桌面端优先 macOS / Linux，移动端优先 iOS / Android PWA + Tailscale Serve 私网直连；不自建完整代码 IDE，不使用 Flutter 重写 UI。
- **验证方式**：需求与技术方案评审前核对路线图。
- **权威出处**：[docs/产品演进路线图.md](../../../../docs/产品演进路线图.md)

---

## 2. UI 与交互规范（`VEECO-UI`）

### `VEECO-UI-001` · 全站零裸原生 `<select>`（统一 `richPicker` + `#apPopover`）
- **状态**：`active`
- **适用范围**：所有用户可达视图、命令栏、气泡、会话框、设置页与 `<dialog>` 模态表单
- **规则**：禁止渲染未包装的可见原生 `<select>`，统一通过 `richPicker()` + 单体 `#apPopover` 渲染；保留 `sr-only` 原生 `<select>` 语义并同步派发 `input` + `change`；动态修改值或选项后调用 `syncApPickerButton()` / `syncAllApPickers()`；在 `<dialog>` 与全屏内正确挂载弹层；伸缩容器内首次点击立即展开菜单。
- **验证方式**：Playwright E2E 零可见裸 `<select>` 硬断言（`tests/ui_smoke.py`、`tests/verify_settings_routing_menu_ui.py`）。
- **权威出处**：[docs/设计规范.md](../../../../docs/设计规范.md)

### `VEECO-UI-002` · 轻操作就地化与聚焦主工作区
- **状态**：`active`
- **适用范围**：工具栏、页头、设置页与高频交互弹窗
- **规则**：高频单字段切换（优先级、执行模式、引擎等）在输入框工具栏就地切换并落库；桌面端页头统一收口至 `#appTitlebar`，避免正文上方堆叠重型二级顶栏；配置型新建/编辑弹窗（如自定义调度策略）须聚焦轻量化并与全局默认配置隔离，低频项默认折叠。
- **验证方式**：桌面深/浅色与移动端截图人工核对信息密度与操作路径。
- **权威出处**：[docs/设计规范.md](../../../../docs/设计规范.md)、[docs/产品工程记录.md](../../../../docs/产品工程记录.md)

### `VEECO-UI-003` · 克制中性配色与无多余外框按钮
- **状态**：`active`
- **适用范围**：全站浅色、暗色与 Codex 皮肤
- **规则**：浅色以 `Slate/Zinc`、暗色以深炭灰与柔白为主骨，主操作按钮沿用主色调，语义色仅用于圆点、小徽标与需人工拍板告警卡；关闭按钮、图标按钮与幽灵按钮默认无边框与分离式焦点框，`<dialog>` 打开时不自动聚焦关闭按钮。
- **验证方式**：真图视觉自检（亮色 + 暗色/Codex 皮肤 + 弹窗打开态）。
- **权威出处**：[docs/设计规范.md](../../../../docs/设计规范.md)

### `VEECO-UI-004` · 内容区与输入卡像素级对齐与极简实时流
- **状态**：`active`
- **适用范围**：像素办公室汇报气泡、全宽任务会话、实时思考与执行状态展示
- **规则**：会话流与底部输入卡严格等宽且左右缘误差 `<= 1.5px`；任务进行中采用无边框两行内联流（`.cf-work-stream`），禁止厚重带框进度卡片或大段模板化等待文案，`<details>` 展开时隐藏重复次行 preview。
- **验证方式**：Playwright 对齐误差 `<= 1.5px` 断言 + 截图复核。
- **权威出处**：[docs/设计规范.md](../../../../docs/设计规范.md)

### `VEECO-UI-005` · 移动端窄屏与多皮肤同步验收
- **状态**：`active`
- **适用范围**：所有前端布局与组件改动
- **规则**：组件改动须同步验证浅色、暗色/Codex 皮肤及 `390×844`（`<= 760px`）移动端窄屏，零横向溢出、清晰对比度、独立点击热区；注意高特异性类名不得覆盖移动端单列媒体查询。
- **验证方式**：Playwright 移动端视口断言（`scrollWidth <= innerWidth`）+ 真图复核。
- **权威出处**：[docs/设计规范.md](../../../../docs/设计规范.md)、[docs/产品工程记录.md](../../../../docs/产品工程记录.md)

### `VEECO-UI-006` · 本机内置与生态 CLI Agent 模型/参数单一数据源与双向同步
- **状态**：`active`
- **适用范围**：`workbench/{providers.py,custom_agents.py,agent_core.py,server.py,agents.py,store.py,handoff.py}`、`static/{views.js,onboarding.js,app.js}`
- **规则**：内置 CLI（`codex`/`claude`/`antigravity`/`gemini`）与生态 CLI（`cli:*`）必须共享统一的模型与参数字段结构（`model`、`local_default_model`、`local_default_effort`、`local_default_speed`、`effort`、`speed`、`context_window`、`capabilities`、`models`、`supports_model_select`、`supports_model_refresh`）、统一的 `/api/providers/cli` 落库通道与统一的 `_resolve_runner_params()` 运行时继承；前端「接入与设置 -> 本机 Agent」行内选择器、会话外层胶囊触发器（`formatExecCascadeTrigger(..., {useLogos: true})`）与级联选单（`#apPopover` / `#apModelParamsPopover`）必须统一经 `findLocalCliAgentSpec()` + `resolveModelParamsContext()` 读取并直接展示实际生效的模型、思考深度与加速档（严禁外层按钮仅显示裸 Agent 名而点开菜单已有勾选，严禁内外两套数据源各自维护）；在 Agent 对话线程切换引擎或模型参数时必须即时经 `POST /api/agent/thread/exec`（草稿新会话同步写入本地导航快照）持久化，刷新页面不丢失。
- **验证方式**：`PYTHONPATH=. python3 -m unittest tests/test_providers_onboarding.py tests/test_custom_agents_and_models.py`、`PYTHONPATH=. python3 tests/verify_unified_cli_agent_hub_ui.py`。
- **权威出处**：[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-03）

### `VEECO-UI-007` · 统一 AG-UI 穿插时间线、执行期直出与完结态 `已工作 Xs ›` 自动收折及 A2UI 1.0 组件目录
- **状态**：`active`
- **适用范围**：`workbench/{a2ui.py,stream_bus.py,store.py,agent_core.py,acp_client.py,codex_client.py,claude_client.py,native_agent.py}`、`static/{a2ui.js,agent.js,office.js,views.js,app.js,app.css}`
- **规则**：Agent 单轮输出统一维护有序 `blocks[]`（`text` | `tool_group` | `thinking` | `a2ui`），保持 `deliveries.body` 仅含最终洁净交付正文（Codex 多 `agentMessage` 跨 `item_id` 切换时须清空前置说明缓冲以确保 SHA-256 与复制正文纯净），`finalize_stream_blocks()` 跨阶段合并必须满足后缀幂等；前端按阶段双态呈现——**执行期（Live）**在 `#sessionLiveDraft` / `#officeBriefingLiveDraft` 实时展示前导说明、默认展开的无外框限高可滚动实时步骤轨迹（`.a2ui-live-tail[open] > .a2ui-tool-drawer.is-live-steps`，已完成步骤打勾保留、当前步骤高亮、自动滚到底部，标题行通过 `.a2ui-live-phase-pill` 与语义动效严格区分纯思考 `思考中`（0 工具）、操作执行中 `执行中`（`第 N 步`）、步间推进 `执行中`（已执行 `>=1` 步时不回退「思考中」或四芒星，直接透出思考摘要或按上步工具推断推进句 + `已完成 N 步`）及流式回复 `回复中`，支持用户手动收起并记住，同时隐藏重复顶部 `.cf-work-stream.is-run` 头栏；读取 `SKILL.md` 渲染书本图标 + `正在阅读 <Name> 技能`），**完结态（Delivered）**自动将全部前置说明（`commentary`）与工具组（`tool_group`）收折进默认闭合的 `<details class="a2ui-worked-fold">`（`已工作 Xs ›`），使交付结果中不裸露引用技能等中间过渡话术，点击 `已工作 Xs ›` 可随时展开完整穿插过程；HTML/图片产物优先呈现 `</> 打开可点击原型` 与缩略图并自动从文件表去重，结构化卡片仅允许映射 `A2UI_CATALOG` 受信任组件白名单（零裸 HTML、严格 CSP）。
- **验证方式**：`PYTHONPATH=. python3 -m unittest tests/test_a2ui_protocol.py`、`PYTHONPATH=. python3 tests/verify_a2ui_timeline_ui.py`、`PYTHONPATH=. python3 tests/verify_live_drawer_scroll_ui.py`。
- **权威出处**：[docs/设计规范.md](../../../../docs/设计规范.md)、[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-03）

---

## 3. 工程健壮性与安全底线（`VEECO-ENG`）

### `VEECO-ENG-001` · 严格 CSP 兼容
- **状态**：`active`
- **适用范围**：`static/*.js`、`static/*.html`、`extensions/` 等所有浏览器端代码
- **规则**：严禁在 HTML 属性或模板字符串中生成内联 `style="..."`；严禁使用 `data:` / `blob:` URL（图像流渲染优先使用 `createImageBitmap` 绘制 `<canvas>` 等 CSP 合规方案）。
- **验证方式**：Playwright E2E 零 console/CSP 报错断言 + 静态检索检查。
- **权威出处**：[docs/设计规范.md](../../../../docs/设计规范.md)、[docs/研发规范.md](../../../../docs/研发规范.md)

### `VEECO-ENG-002` · 定时器与事件监听严格隔离
- **状态**：`active`
- **适用范围**：前端状态轮询、Toast 提示、全局委托事件处理
- **规则**：不同用途定时器（如 `toastTimer` 与 `pollTimer`）必须使用独立句柄，严禁共享导致 `clearTimeout` 误杀；同一 `document` 级冒泡监听若被多个模块注册，关键分发点需做好去重或 `stopImmediatePropagation()`，防止状态被二次覆盖。
- **验证方式**：`tests/ui_smoke.py` 轮询不被 Toast 清除断言 + 对应交互回归。
- **权威出处**：[docs/研发规范.md](../../../../docs/研发规范.md)、[docs/产品工程记录.md](../../../../docs/产品工程记录.md)

### `VEECO-ENG-003` · 子进程共享流读取与 SQLite 并发边界
- **状态**：`active`
- **适用范围**：`workbench/` 子进程监控、SSH/外部命令执行、SQLite 存储层
- **规则**：读取运行中子进程共享临时文件描述符必须使用 `os.fstat(fd).st_size` + `os.pread(fd, ...)`，严禁 `fp.seek()` 污染共享偏移；外部子进程/网络调用移出 SQLite 事务外；禁止多机共享同步运行中的 SQLite 文件，保持单机中心化事务、租约 `claim` 与乐观锁 `revision`。
- **验证方式**：代码审查 + `PYTHONPATH=. python3 -m unittest discover -s tests`。
- **权威出处**：[docs/研发规范.md](../../../../docs/研发规范.md)、[docs/产品演进路线图.md](../../../../docs/产品演进路线图.md)

### `VEECO-ENG-004` · 同类项全仓巡检与真源安全边界
- **状态**：`active`
- **适用范围**：所有缺陷修复、依赖调用、日志与测试输出
- **规则**：修复用户指出的规范或 UI 问题时，必须全仓排查同类入口一并治理；外部命令严禁 shell 拼接注入（`shell=False` + 严格参数校验）；绝不将 API Key、配对码、会话 Token、私有群正文或 `.runtime/` 写入仓库文档、测试产物或 Git。
- **验证方式**：`rg` 全仓排查同类入口 + `git diff --staged` 敏感信息核查。
- **权威出处**：[AGENTS.md](../../../../AGENTS.md)、[docs/研发规范.md](../../../../docs/研发规范.md)

### `VEECO-ENG-005` · 外部 MCP 统一收敛至 Veeco MCP Hub 与 CLI 隔离
- **状态**：`active`
- **适用范围**：`workbench/mcp_hub.py`、`workbench/mcp_server.py`、`workbench/agents.py`、`workbench/agy_core.py`、`workbench/cua.py`、`workbench/my_workflows.py`
- **规则**：外部 MCP 服务统一在 Veeco 注册表纳管，敏感请求头与环境变量强制拆分存入 `<store_root>/mcp_secrets.json`（`0o600`），严禁写入 SQLite 或回显明文；默认开启 CLI 隔离（Codex 隔离 `CODEX_HOME`、Claude `--strict-mcp-config`、Antigravity `mcp_servers`、独立模型 API 复用 Hub 工具环），仅下发当前组织线授权且健康的工具，写操作受 `read_only` / `confirm_write` 门禁约束；宿主私有管道（如 `codex_app`/`node_repl`）不纳入通用 Hub，CLI `rmcp::` 等启动杂音须在实时流中过滤。
- **验证方式**：`PYTHONPATH=. python3 -m unittest tests/test_mcp_hub.py`、`PYTHONPATH=. python3 tests/verify_mcp_hub_ui.py`。
- **权威出处**：[产品与技术设计.md](../../../../产品与技术设计.md)、[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-02）

---

## 4. 桌面端规范（`VEECO-DESK`）

### `VEECO-DESK-001` · Electron 品牌一致性、刘海贴顶与原生资源规范
- **状态**：`active`
- **适用范围**：`desktop/electron/`、`scripts/veeco-electron`
- **规则**：应用名、菜单栏、Dock、关于面板与打包产物统一为 `Veeco`；托盘图标必须使用 PNG 模板文件（`trayTemplate.png` / `@2x`），禁止使用 `data:image/svg+xml`（Electron 无法稳定解析）；macOS 默认经 `scripts/veeco-electron` 增量打包启动 `Veeco.app`（`--dev` 仅用于调试裸进程）；防止刘海桌宠重复实例；macOS 刘海屏桌宠窗口必须启用 `type: 'panel'`、`enableLargerThanScreen: true` 与 `roundedCorners: false` 突破 AppKit 菜单栏下推约束（`Y = 0` 贴顶），并按 `NSScreen` 物理刘海尺寸在 `.bar` 预留居中 `.notch-gap` 避让区、折叠态禁用外溢阴影防止窗口裁切灰框。
- **验证方式**：`node --check desktop/electron/main.js`、`bash -n scripts/veeco-electron`、`npm run pack:mac` 及实机 Quartz 窗口坐标（`Y = 0`）与真图复核。
- **权威出处**：[docs/产品工程记录.md](../../../../docs/产品工程记录.md)

### `VEECO-DESK-002` · 刘海桌宠新待处理消息自动展开、前台已读即消与多入口开关同步
- **状态**：`active`
- **适用范围**：`workbench/server.py`、`desktop/electron/{notch.html,main.js,notch_preload.js,preload.js}`、`macos/ApliotApp/Sources/{NotchPetController.swift,AppDelegate.swift,NativeBridge.swift}`、`static/{views.js,app.js,native_bridge.js}`
- **规则**：`desktop:notch_pet` 配置须维护 `auto_expand`（默认 `true`，部分更新不得覆盖 `enabled`）；当检测到新的未读 `attention` 待处理项（`plan_confirm`、`agent_question`、`blocked`、`candidate`、`workflow_gate`）或产生新版本状态指纹且 `auto_expand=true` 时，顶部灵动岛自动展开提醒；若用户**当前正处于前台主窗口查看该事项**或**在灵动岛内点击该卡片**，必须通过 `POST /api/notch/seen`（`desktop:notch_seen`，绑定 `revision/version/updated` 状态签名）与主进程活跃视图同步立即消除灵动岛提醒并带防回弹冷却收起（保持工作台内任务本身 `blocked/waiting/pending` 真实状态不变，后续新轮次产生新 `revision` 时重新提醒）；状态文案须准确区分 `需接管` 与 `待审批`，外部 CLI/模型须显示真实名称（如 `Hermes`），且运行命令摘要正则仅作用于执行态并带词边界（严禁被 `credentials` 等英文单词内子串误触发）；必须在灵动岛抽屉底部、设置页「外观与界面」（`#set-sec-appearance`）、系统托盘菜单与 `⌘K` 速跳提供双向同步开关。
- **验证方式**：`PYTHONPATH=. python3 -m unittest tests/test_plan_parser_and_notch.py`、`PYTHONPATH=. python3 tests/verify_notch_auto_expand_ui.py`。
- **权威出处**：[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-03）

### `VEECO-DESK-003` · 桌面端 `⌘W` / `Ctrl+W` 统一直接隐藏主窗口并保活后台能力
- **状态**：`active`
- **适用范围**：`desktop/electron/main.js`、`macos/ApliotApp/Sources/AppDelegate.swift`
- **规则**：macOS 下自定义菜单不得遗漏 `CommandOrControl+W` 关闭窗口入口；无论焦点位于工作台主视图还是内嵌 `WebContentsView` 浏览器标签页，按下 `⌘W`（macOS）均须直接隐藏主窗口（`hideMainWindow()` -> `mainWin.hide()` / `orderOut`），保活系统托盘、顶部灵动岛与共享 CDP（`9304`），严禁拦截 `Ctrl+W`（终端/输入框删词）或带 `Shift`/`Alt` 组合键；若主窗口正处于 macOS 原生全屏态，须先退出全屏并在回调中隐藏窗口，防止残留黑屏桌面空间；`⌘Q` 才执行彻底退出。
- **验证方式**：`node --check desktop/electron/main.js`、`PYTHONPATH=. python3 -m unittest tests/test_plan_parser_and_notch.py`、`npm --prefix desktop/electron run pack:mac`。
- **权威出处**：[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-03）

---

## 5. 浏览器池与远程桥接规范（`VEECO-BROW`）

### `VEECO-BROW-001` · 默认隔离浏览器池、非生产 Store 隔离与单页扩展护栏
- **状态**：`active`
- **适用范围**：`workbench/browser_pool.py`、`workbench/store.py`、`workbench/server.py`、`workbench/tab_bridge.py`、`extensions/veeco-tab-bridge/`、`workbench/remote_screen.py`、`static/views.js`
- **规则**：默认强制使用独立隔离 Chrome 池（端口 `9301–9304`），严禁静默触碰个人日常 Chrome；非默认 `.runtime` 的 `Store`（如单元测试临时目录或隔离沙盒，即使未显式注入 `APLIOT_BROWSER_POOL_DIR`）必须经 `pool_root_for_store()` / `pool_root_for_db()` 自动隔离至 `<store_root>/browser-pool`，严禁写入本机 `~/.apliot/browser-pool/registry.json` 耗尽自定义端口池（`9305–9349`），且启动与查询时自动清理已删组织线的孤儿 `line_*` 槽位；设置页不平铺底层驱动或 CDP 端口列表（专属浏览器接管统一走工作台顶栏/菜单入口，桌宠归入 `#set-sec-appearance`，单页扩展与受控桌面接管归入 `#set-sec-devices`）；单标签页扩展仅申请最小权限（`activeTab` + `scripting`），须经 SHA-256 口令与 `tab_id + origin` 双锁定，任务完结自动收回授权；远程受控投屏保持降帧（`<= 2 fps`）与空闲自动断流（`120s`）。
- **验证方式**：`tests/test_browser_pool.py`（含 `test_store_isolated_pool_root_and_orphan_line_prune`）、`tests/verify_settings_cleanup_ui.py`、`tests/test_wave2_wave3_extensions_nodes.py`。
- **权威出处**：[docs/产品演进路线图.md](../../../../docs/产品演进路线图.md)、[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-03）

---

## 6. 官网规范（`VEECO-WEB`）

### `VEECO-WEB-001` · 官网套件边界与动效性能基线
- **状态**：`active`
- **适用范围**：`website/`
- **规则**：保持 `website/assets/` 原始套件零修改，所有 Veeco 定制样式、脚本与画布代码统一收口在 `website/veeco/`；像素舞台静态底图须做离屏缓存、尺寸由 `ResizeObserver` 缓存（绘制帧内禁 `getBoundingClientRect`）、视口外由 `IntersectionObserver` 停绘，并支持 `prefers-reduced-motion` 与窄屏降级。
- **验证方式**：`git diff website/assets/` 为空 + 多断点（`1440 / 1024 / 768 / 390 / 320`）布局与控制台零错验证。
- **权威出处**：[docs/产品工程记录.md](../../../../docs/产品工程记录.md)

---

## 7. 运维、证据与提交规范（`VEECO-OPS`）

### `VEECO-OPS-001` · 强制自检闭环、证据区分与常驻服务核对
- **状态**：`active`
- **适用范围**：所有功能开发、缺陷修复与界面调整
- **规则**：除用户明确说「改了我来 review」或等价跳过外，交付前必须完成语法、单测、E2E 与真图 `read_file` 视觉自检；改动 Python 后端必须重启本地独立守护进程并验证 `127.0.0.1:8765/health` 与 `.runtime/workbench.sqlite3` `PRAGMA integrity_check = ok`；汇报中必须明确区分**离线/合成回归**与**真机实测结果**；外部接入分别记录「发现入口 / 已授权 / 调用成功 / 完整业务验通」。
- **验证方式**：见 [verification-matrix.md](verification-matrix.md)。
- **权威出处**：[AGENTS.md](../../../../AGENTS.md)、[docs/研发规范.md](../../../../docs/研发规范.md)

### `VEECO-OPS-002` · 工程留档与任务粒度本地提交
- **状态**：`active`
- **适用范围**：每次完成验收的改动
- **规则**：关键取舍、真实踩坑、恢复办法与验证证据追加至 `docs/产品工程记录.md`（注明日期及适用模块）；验收通过后默认生成 1 个任务粒度的本地 `git commit`（作者 `victor0210 <305945915@qq.com>`，仅暂存本次任务文件，严禁 `.runtime/`、凭证或未授权他处改动，未经要求不主动 `git push`）。
- **验证方式**：`git status -s`、`git show --stat HEAD`。
- **权威出处**：[AGENTS.md](../../../../AGENTS.md)、[docs/研发规范.md](../../../../docs/研发规范.md)

### `VEECO-OPS-003` · 全流程体验 Review 与多分支走查默认进程隔离并行
- **状态**：`active`
- **适用范围**：Onboarding 到主业务、工作流、像素办公室、异常降级、移动端与多皮肤的全流程体验 Review
- **规则**：执行跨场景流程 Review 或多分支回归时，默认使用 `tests/flow_review_parallel.py`（`run --workers 6` 自动产出 `summary.json` / `report.md` / `ai_review_brief.md` 与逐步截图；`serve` 并行拉起隔离预置沙盒并写 `manifest.json` 供人工或并行 AI 走查）。各分支必须以独立进程（`spawn`）+ 独立临时库/端口/浏览器池运行，严禁线程共享 `os.environ` 或触碰本机 `.runtime/`。
- **验证方式**：`PYTHONPATH=. python3 -m unittest tests/test_flow_review_parallel.py`、`PYTHONPATH=. python3 tests/flow_review_parallel.py run --workers 6 --fail-on p0`。
- **权威出处**：[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-01）、[verification-matrix.md](verification-matrix.md)

---

## 后续新增规范模板（复制使用）

```markdown
### `VEECO-<DOMAIN>-<NNN>` · <简明规范标题>
- **状态**：`active`
- **适用范围**：<具体目录 / 模块 / 场景>
- **规则**：<清晰、可执行的“必须/禁止”条款与例外条件>
- **验证方式**：<可重复执行的命令、断言或视觉检查点>
- **权威出处**：<关联文档或提交/工程记录日期>
```
