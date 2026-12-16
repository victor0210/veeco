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

### `VEECO-PROD-004` · 产品设计默认入口与独立评审
- **状态**　`active`
- **适用范围**　Veeco 需求、方案讨论、功能与交互设计、原型，含纯设计任务。
- **规则**　默认走 `veeco-dev-skill`，以易用性和功能必要性解决核心问题。交付或实施前必须由另一位产品设计 Agent 独立评审，仅用户明确要求只与其讨论时豁免本次产品评审。
- **验证方式**　按[验证矩阵](verification-matrix.md)核查真实评审意见和设计取舍，覆盖可选偏好、明确约束与授权边界。
- **权威出处**　[产品设计基本原则](../../../../docs/设计规范.md#产品设计基本原则)、[技能入口](../SKILL.md)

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

### `VEECO-UI-003` · 克制中性配色、全站 Token 单一真源与无多余外框按钮/输入框
- **状态**：`active`
- **适用范围**：全站浅色、暗色与 Codex 皮肤（含 Agent 工作台、Veeco Bot / DAG / 悬停卡、Plan/QA 选择区、浮层与全部输入框）
- **规则**：以 Agent 工作台色阶（见 [color-design-system.md](color-design-system.md)）为唯一配色真源：浅色纯白中性灰（`#FFFFFF` / `#F7F7F8` / `#EFEFF1`）、暗色纯中性炭灰（`#181818` 画布 / `#1A1A1A` 图标轨 / `#1F1F1F` 侧栏顶栏 / `#222222` 卡片 / `#252525` 浮层 / `#262626` 输入卡 / `#272727` 次级面），子工作区（`--bot-*`、`--hc-*`、Plan/QA 卡）必须别名映射核心 Token，严禁另起偏冷蓝/紫暗灰硬编码色板；主操作按钮沿用主色调，语义色仅用于圆点、小徽标与需人工拍板告警卡；关闭按钮、图标按钮与幽灵按钮默认无边框与分离式焦点框，`<dialog>` 打开时不自动聚焦关闭按钮；所有文本输入框与组合输入卡在聚焦输入态严禁出现浏览器默认 `outline` 或合成外圈 `box-shadow`（仅保留容器 `:focus-within` 柔和 `var(--focus-border)` 边框过渡）。
- **验证方式**：真图视觉自检（亮色 + 暗色/Codex 皮肤 + 弹窗打开态 + Bot 页与工作台对比 + 输入框聚焦态）。
- **权威出处**：[docs/设计规范.md](../../../../docs/设计规范.md)、[color-design-system.md](color-design-system.md)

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

### `VEECO-UI-008` · iOS 阅读层级、图标和手势

- 状态为 active，适用于 iOS 看板和 Bot 会话。
- 分类标题须大于任务标题，采用圆头圆角图标、44 pt 命中区和跟手操作。收起后不得保留可点击操作，不得因左滑进入详情。
- 以 [设计规范 §7](../../../../docs/设计规范.md) 和 [研发规范 §3](../../../../docs/研发规范.md) 为准，按验证矩阵进行模拟器手势及真图验收。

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

### `VEECO-ENG-006` · 后端热路径预算、SQLite 区间查询与具体模型默认直连基线
- **状态**：`active`
- **适用范围**：`workbench/{store,server,providers,custom_agents,agents,native_agent,agent_core,usage,workflow_hub}.py`
- **规则**：
  1. **具体模型默认直连**：`model:*` 执行器默认关闭 `Agent Core`（允许单连接/单任务/单会话显式开启），直连路径走纯对话 I/O（`run_direct_model_stage` / `run_provider_direct_turn`），禁止生成 `task_todolist`、注入知识库/记忆/项目文档摘录、解析 MCP 工具或采集 Git diff 快照。
  2. **禁止 `meta.key LIKE` 全表扫**：所有前缀查询/删除必须调用 `store.meta_prefix_rows()` / `store.delete_meta_prefix()`（基于 `key >= ? AND key < ?` 走主键索引）；`Store.connect()` 保持 `synchronous=NORMAL`、`cache_size=-16000`、`temp_store=MEMORY`。
  3. **单次 `/api/state` 零重复探测**：`snapshot()` 内最多调用 1 次 `providers.list_providers()` 并向下共享 `prov_state`；`list_providers()` 复用 `custom_agents` 与显示名映射；本地 CLI 二进制/配置文件探测须带 mtime/size 或 mock 感知短 TTL 缓存；`lite=1` 轮询响应裁剪 `notes` 摘要并复用 `usage_summary` 缓存。
- **验证方式**：`PYTHONPATH=. python3 -m unittest tests/test_model_agent_core_toggle.py tests/test_perf_optimizations.py`、`EXPLAIN QUERY PLAN` 零 `SCAN meta`。
- **权威出处**：[performance-playbook.md](performance-playbook.md)、[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-07）

### `VEECO-ENG-007` · 多 CLI / 多模型一等公民对等与传输层协议归一化
- **状态**：`active`
- **适用范围**：`workbench/{secretary_pulse,harness,smart_routing,providers,custom_agents,agents,goals_plans,goal_evaluator}.py`
- **规则**：
  1. **多引擎对等与无 API Key 可用性**：Veeco 面向多个 CLI（`codex` / `claude` / `antigravity` / `gemini` / `cli:*`）与多个云端/本地 API 模型协同工作，严禁假定用户只使用单一模型或必须配置直连 API Provider Key；秘书对话、专项拆解（`propose_goal`）、独立终态评估（`goal_evaluator`）与语义路由在无 API Key 时必须无缝复用已启用 CLI 的轻量通道。
  2. **传输层协议容错与防 JSON 泄露**：不同 CLI / 模型在结构化 JSON Prompt 下可能附加 ` ```json ` 围栏、前后自然语言寒暄或同义键名（如 `title` 与 `summary`、`decision` 与 `action`）；必须在传输与解析边界安全剥离围栏、兼容同义字段；格式重试（`format_retry`）续跑轮须保持首轮 `primary_pass` 语义（不丢失 `vision`、`learning`、`select`、`goal` 等首轮能力），且任何解析失败严禁将包含 `{"intent":...}` 的半成品协议 JSON 原样回显给用户对话气泡。
  3. **多模态任务尊重所选代码执行器**：`codex`、`claude`、`antigravity` 等现代 CLI 均原生支持多模态读图；当任务属于代码/界面改动（`flow == "build"`）或命中用户显式绑定的代码通道时，附带截图不得硬改派劫持到单一 CUA 引擎（硬门禁仅限显式 `task_mode == "computer_use"`）。
- **验证方式**：`PYTHONPATH=.:tests python3 -m unittest tests/test_pragmatic_dispatch_and_goals.py tests/test_goal_engineering.py tests/test_custom_agents_and_models.py`。
- **权威出处**：[AGENTS.md](../../../../AGENTS.md)、`docs/engineering-logs/2026-12/20261213-dispatch-harness-goal-audit.md`

### `VEECO-ENG-008` · 跨语种语义契约完备性、零关键词打补丁红线与适度分级编排
- **状态**：`active`
- **适用范围**：`workbench/{harness,agent_core,intent_memory,intent_feedback,secretary_scope,smart_routing,store,agents}.py`
- **规则**：
  1. **跨语种语义契约完备性与零关键词打补丁红线**：用户可能来自任意国家、使用任意人类语言、口语省略或肯定符号（如 `嗯` / `Sounds good` / `それでお願い` / `हाँ` / `👍`）。自然语言意图、跨轮指代、提议确认/消歧与语气理解**必须 100% 建立在语种无关的底层语义状态契约与结构化字段（如 `intent`、`draft_only`）之上**；宿主代码仅校验语种中立的溯源边界（如 `request` 逐字锚定当轮输入防切片/注入，与跨轮汇总 `summary` 职责彻底解耦）、范围隔离与状态不变量。**严禁在遇到某一句口语漏判时，通过堆砌特定语种关键词/短语正则列表（如硬匹配 `"嗯|好|行|yes|ok"`）打补丁**；凡遇语义理解缺口，必须下潜审查底层言语行为契约、多方案提议纪律（禁止把互斥动作如「收纳迁移」与「直接删除」塞进同一个是非问句；多互斥选项下收到笼统附和必须走 `clarify` 消歧）及复核协议 Schema 是否完整。
  2. **二阶目的识别与跨轮连续（严守组织线隔离）**：对描述具体改进痛点的委婉疑问句（任意语种）直接识别落地意图起草 `execute`；询问 Veeco 自身用法直接 `chat` 解答；禁止在用户未要求只读时向 `constraints` 编造只读限制。跨轮提议确认与多轮澄清（含锁线与未锁线）须在校验项目上下文一致性（防 `"personal"` 截图跨项目串线）的前提下自动继承未消费截图与项目归属；右栏仅高亮事项（`focus_kind="matter"`）不得清空历史或阻断自学习；`auto_start` 自动确认同等触发 `intent_feedback.on_candidate_confirmed`；严守 `VEECO-PROD-002`，绝不向未锁线 `line=""` 跨线注入具体项目私有经验。
  3. **适度 `L1–L3` 分级（反 4 阶段膨胀）**：秘书与专项里程碑派发须携带 `_auto_flow_inferred=True`；复杂度评估（`_effective_dispatch_text`）须剥离 `[附带上下文]`、重复摘要与专项契约/边界样板；常规 `build` 任务默认走 `L1`（同引擎单轮直跑）或 `L2`（异构 Reviewer / 需复核时走 `研发与实现 -> 独立验收` 双步闭环），仅真正跨模块高复杂重构才启用 4 阶段 `L3`，且 `L1`/`L2`/`L3` 执行阶段均须一致注入 `【研发执行】` 实改与检查要求。
- **验证方式**：`PYTHONPATH=.:tests python3 -m unittest tests/test_pragmatic_dispatch_and_goals.py tests/test_secretary_smart_harness.py tests/test_routing_replay.py`。
- **权威出处**：[AGENTS.md](../../../../AGENTS.md)、[docs/双向学习.md](../../../../docs/双向学习.md)、`docs/engineering-logs/2026-12/20261213-dispatch-harness-goal-audit.md`

### `VEECO-ENG-009` · Harness × Goal Engineering 实证闭环与反假绿务实测试原则
- **状态**：`active`
- **适用范围**：`workbench/{goals_plans,goal_evaluator,agents,harness}.py`、`tests/`
- **规则**：
  1. **契约透明前移与单一终态裁判**：严格区分「步骤跑完（Output）」与「验收标准实证达标（Outcome）」。派发专项里程碑时须将总目标终态验收契约（核验方式与 `anti_proxy` 防假完成红线）透明注入任务说明；已配置结构化实证标准（`command` / `diff` / `artifact`）的目标统一由独立 `goal_evaluator` 裁决与定向补课，不再重复派生旧式 `final_review` 文本汇总任务；当存在必达标准 `failed` 或待拍板 `replan_decision` 时，任何任务验收或后台对账均不得将目标自动置为 `done`；用户显式执行人工强制完结（`complete`）时须同步将未过标准对齐为 `passed (verified_by='human')`。
  2. **拒绝同义反复与假绿单测**：测试必须驱动真实生产链路与状态落库（如 `chat_turn -> Draft.persist -> SQLite`、审批通过与驳回双路径对照），严禁编写「只测 `json.loads` 字段回显」「靠参数名拼错落入默认 fallback 碰巧通过」或「绕过生产白名单的孤立 mock」测试；涉及 Prompt 与语义路由演进时，除离线确定性边界回归外，须维护可按需执行的 `VEECO_LIVE_EVAL=1` 真模型回归用例。
- **验证方式**：`PYTHONPATH=.:tests python3 -m unittest tests/test_goal_engineering.py tests/test_pragmatic_dispatch_and_goals.py`（可选 `VEECO_LIVE_EVAL=1` 真模型联测）。
- **权威出处**：[AGENTS.md](../../../../AGENTS.md)、[docs/研发规范.md](../../../../docs/研发规范.md)、`docs/engineering-logs/2026-12/20261213-dispatch-harness-goal-audit.md`

### `VEECO-ENG-010` · 调度与意图编排算法双阶段独立 Subagent 对抗审查门禁
- **状态**：`superseded`（2026-12-13 升级并入 `VEECO-ENG-011` 三角色目标自迭代闭环，保留编码前审方案要求并将编码后审查升级为独立 `验收 Agent` 目标驱动体验验收与防过度优化分级机制）
- **适用范围**：同 `VEECO-ENG-011`
- **规则**：已由 `VEECO-ENG-011`（[goal-self-iteration.md](goal-self-iteration.md)）完整承接并扩展。
- **验证方式**：见 `VEECO-ENG-011`。
- **权威出处**：`docs/engineering-logs/2026-12/20261213-semantic-dedup-and-subagent-gate.md`

### `VEECO-ENG-011` · 智能调度与秘书上下文/记忆系统三角色目标自迭代闭环（`goal-self-iteration.md`）
- **状态**：`active`
- **适用范围**：凡涉及智能调度选路/分级、秘书 Harness 入口意图判断、多轮上下文组装/结构化工作记忆/分话题摘要/长期记忆与墓碑治理、任务去重协同或 Goal Engineering 编排评估算法的架构演进与复杂缺陷治理（`workbench/{context_engine,harness,line_routing,smart_routing,collab,secretary_pulse,secretary_review,secretary_scope,secretary_store,intent_memory,intent_feedback,bot_group,agent_core,goals_plans,goal_evaluator,agents}.py`）
- **规则**：
  1. **三角色职责物理隔离（消除确认偏见）**：必须由 [veeco-dev-skill](../SKILL.md) 路由加载并执行 [references/goal-self-iteration.md](goal-self-iteration.md)（原 `veeco-dev-goal-skill`），划分三个独立角色且 **`方案 Review Agent` 与 `验收 Agent` 必须使用两个彼此独立的 Subagent 实例**：
     - **`研发 Agent`（主控架构与研发）**：剖析底层结构根因（严禁针对单次对话 case-by-case 打补丁），输出系统方案、正反评测基准集、生产代码与收敛迭代；
     - **`方案 Review Agent`（独立只读 Subagent #1）**：编码前对抗审查方案可行性、多 CLI 单轮时延/协议容错（`VEECO-ENG-006/007`）、跨语种零关键词补丁（`VEECO-ENG-008`）、确认与组织线/目录重绑隔离（`VEECO-PROD-001/002`）及评测集含金量（`VEECO-ENG-009`），收敛至 `PASS` 后方可进入实现；
     - **`验收 Agent`（独立 Subagent #2 · QA + 产品目标验收）**：实现后**不得仅跑现成单测**，必须直接依据用户核心目标制定验收计划，构造多轮拟真交互与真模型探针（`VEECO_LIVE_EVAL=1`）主动挖掘系统设计盲区与用户体验不足，出具分级反馈报告驱动闭环。
  2. **防过度优化四级分流（`P0–P3`）与有界收敛**：`验收 Agent` 将发现项划分为 `P0`（安全/脑裂/崩溃阻断）、`P1`（高频多轮体验与共性设计短板）、`P2`（中低频后续增强）、`P3`（极小概率/偏僻刁钻分支）；**仅 `P0` 与 `P1` 自动回流 `研发 Agent` 推进下一轮系统化优化**（最多 3 轮收敛至 `P0=0, P1=0`，保持已有基准单调不退化且常规轮 `calls=1`）；**对 `P3` 极低频偏僻分支仅在验收报告中透明体现（`REPORT_ONLY`），严禁自动追改堆砌特例或污染 Prompt 信噪比**。
- **验证方式**：`scripts/verify.sh --ci`（含 `veeco-dev-skill` 单一入口与 `references/goal-self-iteration.md` 完整性检查、`tests/test_routing_replay.py` 460 项、`tests/test_context_memory_540.py` 540+ 项正常/异常基准）、`VEECO_LIVE_EVAL=1` 真模型多轮实测，以及会话/工程记录中留存的 `方案 Review Agent` 与 `验收 Agent` 分级验收报告。
- **权威出处**：[goal-self-iteration.md](goal-self-iteration.md)、[AGENTS.md](../../../../AGENTS.md)、[docs/specs/context-and-memory-v0.4.0.md](../../../../docs/specs/context-and-memory-v0.4.0.md)

---


### `VEECO-ENG-012` · 开发手记与选题维护

- **状态**　active。适用于 Veeco 开发排查、验收和版本收尾。
- **规则**　有可复用经验时复用工程证据，更新仓外素材卡及选题计划。普通开发记录按既有流程处理。
- **验证**　用一次有对照实验的修复、同一修复的重复收尾和一次普通文案修改，检查分别为新增或补证、沿用原卡、跳过。
- **权威出处**　[开发手记](dev-notes.md)。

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

### `VEECO-DESK-003` · 桌面端 `⌘W` / `Ctrl+W` 分层关闭（优先关闭浮层/右侧面板与页签，无展开面板时再隐藏主窗口）与 `⇧⌘W` 直隐
- **状态**：`active`
- **适用范围**：`desktop/electron/{main.js,tab_state.js,preload.js}`、`static/{native_bridge.js,app.js,browser_live.js}`、`macos/ApliotApp/Sources/{AppDelegate.swift,EmbeddedBrowserController.swift}`
- **规则**：桌面端菜单与 `before-input-event` 保留 `CommandOrControl+W` 快捷关闭，同时提供 `CommandOrControl+Shift+W`（`⇧⌘W`）强制隐藏主窗口；`⌘W` 必须按「独立副窗口 → 内置浏览器标签页（多标签切至相邻页，最后 1 页重置为 `about:blank` 保活 `9304` CDP 并关闭浏览器页签） → 全屏浏览器/模态弹窗/设置/未竟浮层 → 右侧面板页签与面板本身（文件预览 `file`、代码变更 `review`、浏览器 `browser` 依次关闭，仅剩 `home` 时连同右侧面板一起收起；处于 `home` 时直接收起右侧面板） → 办公室右侧抽屉/剧场 → 无任何打开面板/浮层时隐藏 Veeco 主窗口」分层处理；严禁长按 `isAutoRepeat` 误触发隐藏主窗口；全屏态须先退出全屏再隐藏；保留 macOS `Ctrl+W` 删词；`⌘Q` 才彻底退出。
- **验证方式**：`node --check desktop/electron/main.js`、`node --test tests/electron_tab_state.test.cjs`、`PYTHONPATH=. python3 -m unittest tests/test_plan_parser_and_notch.py`。
- **权威出处**：[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-03 / 2026-12-07）

### `VEECO-DESK-004` · 客户端前后台分级降频、隐藏态动画冻结与无头浏览器池资源回收基线
- **状态**：`active`
- **适用范围**：`static/{app.js,app.css,native_bridge.js}`、`desktop/electron/main.js`、`workbench/browser_pool.py`
- **规则**：
  1. **后台全量动画冻结**：窗口隐藏（`html.is-win-bg`）必须暂停全部 CSS 动画（`*` / `*::before` / `*::after`）；失焦态（`html.is-win-unfocused`）暂停装饰性后台扫描动画；回到前台立即恢复并按需补拉最新状态。
  2. **前后台分级轮询**：`scheduleNextRefresh()` 必须按「隐藏暂停轮询（15s 兜底）→ 失焦降频（5s/15s）→ 前景活跃（SSE 在线 3s / 无 SSE 2s）→ 前景空闲（10s）」分级节流；`Notch` 关闭时轮询间隔放宽至 `15s`；高频时钟文本更新前先比对 `textContent` 避免无效重排。
  3. **无头浏览器降耗与及时回收**：`browser_pool` `headless` 模式默认附加 `--disable-gpu --mute-audio --force-device-scale-factor=1`（按需环境变量覆写）；`idle_reap_loop` 启动后 15s 执行首次回收并每 3 分钟巡检，默认回收超过 15 分钟（`900s`）无活跃租约与查看者的无头槽位。
- **验证方式**：`PYTHONPATH=. python3 -m unittest tests/test_browser_pool.py tests/test_perf_optimizations.py`、`tests/ui_smoke.py`（定时器隔离）。
- **权威出处**：[performance-playbook.md](performance-playbook.md)、[docs/产品工程记录.md](../../../../docs/产品工程记录.md)（2026-12-07）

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
- **规则**：除用户明确要求跳过外，交付前必须完成语法、单测、E2E 与真图 `read_file` 视觉自检；改动需要重启的组件时遵循 `VEECO-OPS-004` 自动重启并验证 `127.0.0.1:8765/health` 与 `.runtime/workbench.sqlite3` `PRAGMA integrity_check = ok`；汇报区分**离线/合成回归**与**真机实测结果**。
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

### `VEECO-OPS-004` · 需要重启的改动默认自动重启生效（免询问）
- **状态**：`active`
- **适用范围**：全部需要重启本地服务、桌面客户端或后台进程才能生效的 Veeco 改动（包括 Python 后端 `local.apliot.server` / Linux `veeco.service`、Electron 桌面端 `Veeco.app` / `scripts/veeco-electron`、macOS 原生壳、隔离浏览器池、隧道/转发守护进程等；不含远端生产服务器未授权变更）
- **规则**：在 Veeco 仓内完成任何需要重启才能生效的改动并验证通过后，**默认直接自动重启对应组件并核验健康状态，严禁停下来询问用户或要求用户手动重启**（仅当用户当轮明确说明「暂不重启」时例外；本机服务端自带会话恢复，无需因其他运行中会话暂停等待）。若当前 Agent 运行在 Veeco 托管的任务内部，禁止直接同步向宿主 `local.apliot.server` 发送 `SIGTERM` 导致当轮回复中断，必须派发独立脱离的后台守护脚本待本轮回复落盘后自动触发重启并核验 `/health`。
- **验证方式**：服务端验证 `curl -sf http://127.0.0.1:8765/health` 返回 `{"ok":true}` 与只读 `PRAGMA integrity_check = ok`；桌面端及其他组件核验新进程 PID 存活且变更生效，见 [verification-matrix.md](verification-matrix.md)。
- **权威出处**：[AGENTS.md](../../../../AGENTS.md)、[docs/研发规范.md](../../../../docs/研发规范.md)、[verification-matrix.md](verification-matrix.md)

---

## 8. 多人协作与稳定门禁（`VEECO-COLLAB`）

### `VEECO-COLLAB-001` · 受保护主干、`dev/pc` PC 本地集测分支与 Worktree 隔离双模式
- **状态**：`active`
- **适用范围**：所有新功能开发、缺陷修复、UI 调整、重构、文档规范更新与多 Agent 并发任务
- **规则**：严禁直接在 `master` 上做未验收开发、提交或直推（由 `.githooks/pre-commit` 与 `pre-push` 强制拦截）。日常开发采用双模式：
  1. **PC 统一本地开发测试分支 `dev/pc`（纯本地）**：主仓常驻 `dev/pc` 运行 `127.0.0.1:8765` 与 `Veeco.app` 以真实数据叠加验证全部 PC 改动；当用户明确指定统一在 `dev/pc` 开发时，可直接在 `dev/pc` 做单线开发与原子 Conventional Commit；各功能 Worktree 验毕后可通过 `make wt-land BRANCH=<branch>` 合并进 `dev/pc`（**不强制删除原 Worktree**）；`.githooks/pre-push` 默认拦截意外推送 `dev/pc`（仅 `VEECO_ALLOW_DEV_PUSH=1` 放行备份）；仅在准备发版时由用户手动审查并合入 `master`。因主仓共用真实 `.runtime/`，必须严守 `VEECO-COLLAB-003`（SQLite 仅增量兼容迁移）。
  2. **并行隔离**：并行任务使用独立持久化 Worktree。原先默认从 `dev/pc` 切出的规则已由 `VEECO-COLLAB-005` 替代。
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

### `VEECO-COLLAB-005` · 未指定开发分支时选择最高版本
- **状态**：`active`
- **适用范围**：日常开发、修复、文档及并行 Worktree 选基线。
- **规则**：用户显式目标优先，未指定时选版本号最高的 `feat/veeco-vX.Y.Z`。不从旧目录推定目标，遵守 `VEECO-COLLAB-001` 的主干保护和并行隔离要求。
- **验证方式**：`bash scripts/wt.sh default-base`、`tests/test_collab_governance.py`。
- **权威出处**：[协作规范 §2.2](collaboration-workflow.md)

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
