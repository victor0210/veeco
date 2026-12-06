# Veeco 项目规范注册表（Project Norms Registry）

本文件是 Veeco 长期持续迭代的**结构化规范清单**。所有跨任务生效的项目约束、协作门禁、踩坑护栏与设计/工程基线均按域编号登记，确保每次迭代有据可查、可验证、可废止。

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
| `VEECO-COLLAB` | 多人协作、Worktree 隔离、钩子门禁、向后兼容与审查机制 |
| `VEECO-REL` | 版本单源、独立打包、自动发版、更新推送与高速下载链路 |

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
- **验证方式**：Playwright E2E 零可见裸 `<select>` 硬断言（`tests/ui_smoke.py`、`tests/verify_settings_routing_menu_ui.py`、`scripts/verify.sh`）。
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
- **规则**：内置 CLI（`codex`/`claude`/`antigravity`/`gemini`）与生态 CLI（`cli:*`）必须共享统一的模型与参数字段结构、统一的 `/api/providers/cli` 落库通道与统一的 `_resolve_runner_params()` 运行时继承；前端「接入与设置 -> 本机 Agent」行内选择器、会话外层胶囊触发器与级联选单必须统一读取并展示实际生效的模型、思考深度与加速档；在 Agent 对话线程切换引擎或模型参数时必须即时经 `POST /api/agent/thread/exec` 持久化，刷新页面不丢失。
- **验证方式**：`PYTHONPATH=. python3 -m unittest tests/test_providers_onboarding.py tests/test_custom_agents_and_models.py`、`PYTHONPATH=. python3 tests/verify_unified_cli_agent_hub_ui.py`。
- **权威出处**：[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-03）

### `VEECO-UI-007` · 统一 AG-UI 穿插时间线、执行期直出与完结态 `已工作 Xs ›` 自动收折及 A2UI 1.0 组件目录
- **状态**：`active`
- **适用范围**：`workbench/{a2ui.py,stream_bus.py,store.py,agent_core.py,acp_client.py,codex_client.py,claude_client.py,native_agent.py}`、`static/{a2ui.js,agent.js,office.js,views.js,app.js,app.css}`
- **规则**：Agent 单轮输出统一维护有序 `blocks[]`（`text` | `tool_group` | `thinking` | `a2ui`），保持 `deliveries.body` 仅含最终洁净交付正文（Codex 多 `agentMessage` 跨 `item_id` 切换时须清空前置说明缓冲以确保 SHA-256 与复制正文纯净），`finalize_stream_blocks()` 跨阶段合并必须满足后缀幂等；前端按阶段双态呈现——**执行期（Live）**在 `#sessionLiveDraft` / `#officeBriefingLiveDraft` 实时展示前导说明、默认展开的无外框限高可滚动实时步骤轨迹（`.a2ui-live-tail[open] > .a2ui-tool-drawer.is-live-steps`，已完成步骤打勾保留、当前步骤高亮、自动滚到底部，标题行通过 `.a2ui-live-phase-pill` 与语义动效严格区分纯思考 `思考中`（0 工具）、操作执行中 `执行中`（`第 N 步`）、步间推进 `执行中`（已执行 `>=1` 步时不回退「思考中」或四芒星，直接透出思考摘要或按上步工具推断推进句 + `已完成 N 步`）及流式回复 `回复中`，支持用户手动收起并记住，同时隐藏重复顶部 `.cf-work-stream.is-run` 头栏；读取 `SKILL.md` 渲染书本图标 + `正在阅读 <Name> 技能`），**完结态（Delivered）**自动将全部前置说明（`commentary`）与工具组（`tool_group`）收折进默认闭合的 `<details class="a2ui-worked-fold">`（`已工作 Xs ›`），使交付结果中不裸露引用技能等中间过渡话术，点击 `已工作 Xs ›` 可随时展开完整穿插过程；HTML/图片产物优先呈现 `</> 打开可点击原型` 与缩略图并自动从文件表去重，结构化卡片仅允许映射 `A2UI_CATALOG` 受信任组件白名单（零裸 HTML、严格 CSP）。
- **验证方式**：`PYTHONPATH=. python3 -m unittest tests/test_a2ui_protocol.py`、`PYTHONPATH=. python3 tests/verify_a2ui_timeline_ui.py`、`PYTHONPATH=. python3 tests/verify_live_drawer_scroll_ui.py`。
- **权威出处**：[docs/设计规范.md](../../../../docs/设计规范.md)、[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-03 / 2026-12-05）

---

## 3. 工程健壮性与安全底线（`VEECO-ENG`）

### `VEECO-ENG-001` · 严格 CSP 兼容
- **状态**：`active`
- **适用范围**：`static/*.js`、`static/*.html`、`extensions/` 等所有浏览器端代码
- **规则**：严禁在 HTML 属性或模板字符串中生成内联 `style="..."`；严禁使用 `data:` / `blob:` URL（图像流渲染优先使用 `createImageBitmap` 绘制 `<canvas>` 等 CSP 合规方案，进度条使用 `<progress>`）。
- **验证方式**：Playwright E2E 零 console/CSP 报错断言 + `scripts/verify.sh` 静态检索检查。
- **权威出处**：[docs/设计规范.md](../../../../docs/设计规范.md)、[docs/研发规范.md](../../../../docs/研发规范.md)

### `VEECO-ENG-002` · 定时器与事件监听严格隔离
- **状态**：`active`
- **适用范围**：前端状态轮询、Toast 提示、更新检查轮询、全局委托事件处理
- **规则**：不同用途定时器（如 `toastTimer`、`pollTimer` 与更新轮询句柄）必须使用独立句柄，严禁共享导致 `clearTimeout` 误杀；同一 `document` 级冒泡监听若被多个模块注册，关键分发点需做好去重或 `stopImmediatePropagation()`，防止状态被二次覆盖。
- **验证方式**：`tests/ui_smoke.py` 轮询不被 Toast 清除断言 + 对应交互回归。
- **权威出处**：[docs/研发规范.md](../../../../docs/研发规范.md)、[docs/产品工程记录.md](../../../../docs/产品工程记录.md)

### `VEECO-ENG-003` · 子进程共享流读取与 SQLite 并发边界
- **状态**：`active`
- **适用范围**：`workbench/` 子进程监控、SSH/外部命令、更新检查与网络调用、SQLite 存储层
- **规则**：读取运行中子进程共享临时文件描述符必须使用 `os.fstat(fd).st_size` + `os.pread(fd, ...)`，严禁 `fp.seek()` 污染共享偏移；外部子进程/网络请求（含 GitHub API / 镜像测速 / 推送投递）必须移出 `with store.tx():` 事务外；保持单机中心化事务、租约 `claim` 与乐观锁 `revision`。
- **验证方式**：代码审查 + `PYTHONPATH=. python3 -m unittest discover -s tests`。
- **权威出处**：[docs/研发规范.md](../../../../docs/研发规范.md)、[docs/产品演进路线图.md](../../../../docs/产品演进路线图.md)

### `VEECO-ENG-004` · 同类项全仓巡检与真源安全边界
- **状态**：`active`
- **适用范围**：所有缺陷修复、依赖调用、日志、测试输出与公共文档
- **规则**：修复用户指出的规范或 UI 问题时，必须全仓排查同类入口一并治理；外部命令严禁 shell 拼接注入（`shell=False` + 严格参数校验）；绝不将 API Key、配对码、会话 Token、私有群正文、个人 `/Users/<non-demo>/` 路径或 `.runtime/` 写入仓库文档、测试产物或 Git。
- **验证方式**：`scripts/verify.sh` 自动卫生扫描 + `git diff --staged` 核查。
- **权威出处**：[AGENTS.md](../../../../AGENTS.md)、[docs/研发规范.md](../../../../docs/研发规范.md)

### `VEECO-ENG-005` · 外部 MCP 统一收敛至 Veeco MCP Hub 与 CLI 隔离
- **状态**：`active`
- **适用范围**：`workbench/mcp_hub.py`、`workbench/mcp_server.py`、`workbench/agents.py`、`workbench/agy_core.py`、`workbench/cua.py`、`workbench/my_workflows.py`
- **规则**：外部 MCP 服务统一在 Veeco 注册表纳管，敏感请求头与环境变量强制拆分存入 `<store_root>/mcp_secrets.json`（`0o600`），严禁写入 SQLite 或回显明文；默认开启 CLI 隔离，仅下发当前组织线授权且健康的工具，写操作受 `read_only` / `confirm_write` 门禁约束。
- **验证方式**：`PYTHONPATH=. python3 -m unittest tests/test_mcp_hub.py`、`PYTHONPATH=. python3 tests/verify_mcp_hub_ui.py`。
- **权威出处**：[产品与技术设计.md](../../../../产品与技术设计.md)、[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-02）

---

## 4. 桌面端规范（`VEECO-DESK`）

### `VEECO-DESK-001` · Electron 品牌一致性、刘海贴顶与原生资源规范
- **状态**：`active`
- **适用范围**：`desktop/electron/`、`scripts/veeco-electron`
- **规则**：应用名、菜单栏、Dock、关于面板与打包产物统一为 `Veeco`；托盘图标必须使用 PNG 模板文件（`trayTemplate.png` / `@2x`），禁止使用 `data:image/svg+xml`；macOS 默认经 `scripts/veeco-electron` 增量打包启动 `Veeco.app`；防止刘海桌宠重复实例；macOS 刘海屏桌宠窗口必须启用 `type: 'panel'`、`enableLargerThanScreen: true` 与 `roundedCorners: false` 突破 AppKit 菜单栏下推约束（`Y = 0` 贴顶），并预留居中 `.notch-gap` 避让区、折叠态禁用外溢阴影。
- **验证方式**：`node --check desktop/electron/main.js`、`bash -n scripts/veeco-electron`、`npm run pack:mac` 及实机 Quartz 窗口坐标复核。
- **权威出处**：[docs/产品工程记录.md](../../../../docs/产品工程记录.md)

### `VEECO-DESK-002` · 刘海桌宠新待处理消息自动展开、前台已读即消与多入口开关同步
- **状态**：`active`
- **适用范围**：`workbench/server.py`、`desktop/electron/{notch.html,main.js,notch_preload.js,preload.js}`、`macos/ApliotApp/Sources/{NotchPetController.swift,AppDelegate.swift,NativeBridge.swift}`、`static/{views.js,app.js,native_bridge.js}`
- **规则**：`desktop:notch_pet` 配置须维护 `auto_expand`（默认 `true`）；当检测到新未读 `attention` 待处理项或新版本状态指纹且 `auto_expand=true` 时自动展开；前台主窗口查看或点击卡片后立即通过 `POST /api/notch/seen` 消警收起；灵动岛、设置页、托盘与 `⌘K` 提供双向同步开关。
- **验证方式**：`PYTHONPATH=. python3 -m unittest tests/test_plan_parser_and_notch.py`、`PYTHONPATH=. python3 tests/verify_notch_auto_expand_ui.py`。
- **权威出处**：[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-03）

### `VEECO-DESK-003` · 桌面端 `⌘W` / `Ctrl+W` 统一直接隐藏主窗口并保活后台能力
- **状态**：`active`
- **适用范围**：`desktop/electron/main.js`、`macos/ApliotApp/Sources/AppDelegate.swift`
- **规则**：macOS 下自定义菜单保留 `CommandOrControl+W` 关闭窗口入口；无论焦点位于工作台主视图还是内嵌 `WebContentsView`，按下 `⌘W` 均须直接隐藏主窗口并保活托盘、灵动岛与共享 CDP（`9304`）；全屏态须先退出全屏再隐藏；`⌘Q` 才彻底退出。
- **验证方式**：`node --check desktop/electron/main.js`、`PYTHONPATH=. python3 -m unittest tests/test_plan_parser_and_notch.py`。
- **权威出处**：[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-03）

---

## 5. 浏览器池与远程桥接规范（`VEECO-BROW`）

### `VEECO-BROW-001` · 默认隔离浏览器池、非生产 Store 隔离、Worktree 端口偏移与单页扩展护栏
- **状态**：`active`
- **适用范围**：`workbench/browser_pool.py`、`workbench/store.py`、`workbench/server.py`、`workbench/tab_bridge.py`、`extensions/veeco-tab-bridge/`、`workbench/remote_screen.py`、`static/views.js`
- **规则**：默认强制使用独立隔离 Chrome 池（端口 `9301–9304`），严禁静默触碰个人日常 Chrome；非默认 `.runtime` 的 `Store` 必须经 `pool_root_for_store()` / `pool_root_for_db()` 自动隔离至 `<store_root>/browser-pool`；多 Worktree 并行运行时通过 `APLIOT_BROWSER_PORT_OFFSET`（`0..5000`，默认 `0`）隔离 CDP 端口，杜绝端口碰撞；单标签页扩展仅申请最小权限（`activeTab` + `scripting`），经 SHA-256 口令与 `tab_id + origin` 双锁，完结收回；远程控屏降帧（`<= 2 fps`）且空闲 `120s` 自动断流。
- **验证方式**：`tests/test_browser_pool.py`、`tests/verify_settings_cleanup_ui.py`、`tests/test_wave2_wave3_extensions_nodes.py`。
- **权威出处**：[docs/产品演进路线图.md](../../../../docs/产品演进路线图.md)、[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-03 / 2026-12-06）

---

## 6. 官网规范（`VEECO-WEB`）

### `VEECO-WEB-001` · 官网套件边界与动效性能基线
- **状态**：`active`
- **适用范围**：`website/`
- **规则**：保持 `website/assets/` 原始套件零修改，所有 Veeco 定制样式、脚本与画布代码统一收口在 `website/veeco/`；像素舞台静态底图离屏缓存、尺寸由 `ResizeObserver` 缓存、视口外停绘，支持 `prefers-reduced-motion` 与窄屏降级。
- **验证方式**：`git diff website/assets/` 为空 + 多断点验证。
- **权威出处**：[docs/产品工程记录.md](../../../../docs/产品工程记录.md)

---

## 7. 运维、证据与提交规范（`VEECO-OPS`）

### `VEECO-OPS-001` · 强制自检闭环、证据区分与常驻服务核对
- **状态**：`active`
- **适用范围**：所有功能开发、缺陷修复与界面调整
- **规则**：除用户明确要求跳过外，交付前必须完成语法、单测、E2E 与真图 `read_file` 视觉自检；改动 Python 后端必须重启本地独立守护进程并验证 `127.0.0.1:8765/health` 与 `.runtime/workbench.sqlite3` `PRAGMA integrity_check = ok`；汇报区分**离线/合成回归**与**真机实测结果**。
- **验证方式**：见 [verification-matrix.md](verification-matrix.md)。
- **权威出处**：[AGENTS.md](../../../../AGENTS.md)、[docs/研发规范.md](../../../../docs/研发规范.md)

### `VEECO-OPS-002` · 零冲突碎片工程留档与多人实名逐改小步提交（快速回溯）
- **状态**：`active`
- **适用范围**：每次新改动及阶段性修改
- **规则**：关键取舍、真实踩坑、恢复办法与验证证据以独立碎片文件记录至 `docs/engineering-logs/YYYY-MM/YYYYMMDD-<slug>.md`（[docs/产品工程记录.md](../../../../docs/产品工程记录.md) 仅作索引，严禁向只读归档 `docs/engineering-logs/archive-2026-11-12.md` 追加）；**每一次有意义的独立修改、缺陷修复或阶段里程碑验收通过后，必须在当前独立 worktree 分支上及时记录 1 个清晰、原子化的本地 `git commit`**（必须使用协作者本人真实 Git `user.name`/`user.email`，严禁冒用或硬编码他人作者身份，AI 协助可附 `Co-authored-by:`；Conventional Commits 格式，仅暂存本次改动文件，严禁 `.runtime/`、凭证或未授权他处改动，未经要求不主动 `git push`），确保任意单次修改都能通过 `git log` / `git revert` 秒级定位与快速回溯。
- **验证方式**：`git status -s`、`git log --oneline -n 5`、`git show --stat HEAD`、`scripts/verify.sh --ci`。
- **权威出处**：[AGENTS.md](../../../../AGENTS.md)、[docs/研发规范.md](../../../../docs/研发规范.md)

### `VEECO-OPS-003` · 全流程体验 Review 与多分支走查默认进程隔离并行
- **状态**：`active`
- **适用范围**：Onboarding 到主业务、工作流、像素办公室、异常降级、移动端与多皮肤的全流程体验 Review
- **规则**：执行跨场景流程 Review 或多分支回归时，默认使用 `tests/flow_review_parallel.py`，各分支以独立进程（`spawn`）+ 独立临时库/端口/浏览器池运行，严禁线程共享 `os.environ` 或触碰本机 `.runtime/`。
- **验证方式**：`PYTHONPATH=. python3 -m unittest tests/test_flow_review_parallel.py`、`PYTHONPATH=. python3 tests/flow_review_parallel.py run --workers 6 --fail-on p0`。
- **权威出处**：[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-01）、[verification-matrix.md](verification-matrix.md)

---

## 8. 多人协作与稳定门禁（`VEECO-COLLAB`）

### `VEECO-COLLAB-001` · 默认每次新改动独立持久化 Git Worktree 与短分支隔离
- **状态**：`active`
- **适用范围**：所有新功能开发、缺陷修复、UI 调整、重构、文档规范更新与多 Agent 并发任务
- **规则**：**默认规则：每一次新改动（无论主工作区是否干净、无论单人还是多人/多 Agent 并行）都必须通过 `make wt-new BRANCH=<type>/<scope>-<slug>` 在主仓同级持久化目录 `../veeco-worktrees/<branch-slug>` 新建隔离 `git worktree` 与独立短生命周期分支**（`/tmp/veeco-*` 仅用于自动化测试与临时实验），严禁直接在主工作目录 `master` 上做未验收开发、提交或直推（由 `.githooks/pre-commit` 与 `pre-push` 强制拦截）；多 Worktree 并行运行时须用 `make wt-env` 隔离端口、数据目录与 `APLIOT_BROWSER_PORT_OFFSET`；开发过程中每次有意义的修改都及时在独立分支记录原子 commit，全部验收经 PR 合入 `master` 后用 `make wt-clean APPLY=1` 清理（仅在用户明确指定「就在当前目录直接改」时例外）。
- **验证方式**：`make wt-list`、`tests/test_collab_governance.py`、`.githooks/{pre-commit,pre-push}`、`.github/CODEOWNERS` 与 GitHub 分支保护规则。
- **权威出处**：[collaboration-workflow.md](collaboration-workflow.md)

### `VEECO-COLLAB-002` · 拉仓默认钩子与本地/CI 全覆盖验证对等
- **状态**：`active`
- **适用范围**：所有本地提交、推送与 GitHub Actions CI
- **规则**：拉取代码后默认执行 `bash scripts/setup-dev.sh`（或 `npm install` `prepare` 自动挂接 `.githooks`），本地 `pre-commit`、`commit-msg`、`pre-push` 与远端 CI 统一调用 `scripts/verify.sh` 执行完全同源的递归 Python 语法校验、前端/Electron/扩展/云中继 JS/MJS 语法校验、diff 级 CSP（内联 `style=` / `data:` / `blob:`）与裸 `<select>` 检查、脱敏扫描（含全部新工程日志碎片）、三端白名单、Skill 软链一致性及 Node（`weekly_preview` + `relay`）/Python 测试；禁止在常规流程使用 `--no-verify` 跳过检查。
- **验证方式**：`bash scripts/setup-dev.sh --check`、`bash scripts/verify.sh --ci`、`tests/test_collab_governance.py`、`.github/workflows/ci.yml`。
- **权威出处**：[collaboration-workflow.md](collaboration-workflow.md)

### `VEECO-COLLAB-003` · SQLite/API 向后兼容与三端静态白名单同步
- **状态**：`active`
- **适用范围**：`workbench/store.py`、`workbench/server.py`、`remote_access.py`、`cf_tunnel.py`、`static/index.html`、`ios/`、`android/`、`desktop/`、`extensions/`
- **规则**：SQLite 表结构调整必须只增不破坏（保留旧字段兼容读取，禁止直接删改导致旧库或双端崩溃）；`/api/state` 与关键 API 新增字段必须带安全默认值且兼容最近 2 个次版本移动端与扩展；`static/index.html` 引用任何顶层 `.js`/`.css` 资源时，必须同步更新 `workbench/server.py`、`remote_access.py` 与 `cf_tunnel.py` 三处静态白名单。
- **验证方式**：`scripts/verify.sh` 静态白名单三端一致性自动校验 + `tests/test_private_access.py` + `tests/test_workbench.py`。
- **权威出处**：[collaboration-workflow.md](collaboration-workflow.md)、[docs/产品工程记录.md](../../../../docs/产品工程记录.md)

### `VEECO-COLLAB-004` · Conventional Commits、零敏感泄露与 `L0–L3` 风险分级审查
- **状态**：`active`
- **适用范围**：全部 Git 提交、Pull Request 与 AI 代理自动发现桥梁（`AGENTS.md` / `CLAUDE.md` / `.cursor/` / `.github/copilot-instructions.md`）
- **规则**：所有提交消息与 PR 标题必须符合 Conventional Commits（`type(scope): summary`）并使用协作者本人真实身份；PR 必须在模板勾选 `L0–L3` 风险分级（由 CI `pr-governance` 自动拦截未勾选或低报 `L3` 安全/发版/CI 改动，超 400 行有效代码自动预警），`L2/L3` 核心与安全模块需对应域 `CODEOWNERS` 审查；提交与日志中绝不允许出现真实凭证、`.runtime/`、私有群原文或本机个人用户名路径。
- **验证方式**：`.githooks/commit-msg`、`scripts/verify.sh --ci`、`.github/workflows/ci.yml`（`pr-title` & `pr-governance`）。
- **权威出处**：[collaboration-workflow.md](collaboration-workflow.md)、[CONTRIBUTING.md](../../../../CONTRIBUTING.md)

---

## 9. 版本发布、更新推送与高速下载链路（`VEECO-REL`）

### `VEECO-REL-001` · 分层单源版本、Tag 血缘校验、Pre-release 隔离与更新/镜像下载链路
- **状态**：`active`
- **适用范围**：`VERSION`、`CHANGELOG.md`、`scripts/bump-version.py`、`scripts/release-prepare.py`、`workbench/app_update.py`、`static/app_update.{js,css}`、`desktop/electron/`、`.github/workflows/release.yml`
- **规则**：桌面核心组（`VERSION`、`desktop/electron/package.json`、`macos/ApliotApp/Info.plist`）以根目录 `VERSION` 为单一真源由 `scripts/bump-version.py` 强同步；iOS、Android 与 Chrome 扩展按商店节奏独立演进（后端兼容最近 2 个次版本），大版本对齐可使用 `--sync-all` 且绝不覆写单调递增的商店构建号（`CURRENT_PROJECT_VERSION`/`versionCode`）；正式发版前须通过 `scripts/release-prepare.py check`，`release.yml` 强制校验正式 Tag 血缘位于 `origin/master`（或显式授权的 `hotfix/*`）、仅注入当期 `CHANGELOG.md` 段落，并将 `-alpha`/`-beta`/`-rc` 预发布 Tag 路由至 `--prerelease` 与 `prerelease.json`（绝不覆盖正式通道 `latest.json`）；Electron 打包应用经 `extraResources` 内置 Python 后端并落盘至可写 `appData/Veeco/runtime`，更新探测在 SQLite 事务外支持 ETag、多镜像并发测速与 SHA-256 强制校验。
- **验证方式**：`scripts/verify.sh` 版本一致性校验、`scripts/release-prepare.py check`、`tests/test_collab_governance.py`、`tests/test_app_update.py`、`tests/verify_app_update_ui.py`、`npm --prefix desktop/electron run dist:mac`。
- **权威出处**：[collaboration-workflow.md](collaboration-workflow.md)、[docs/产品工程记录.md](../../../../docs/产品工程记录.md)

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
