# 2026-12-07 · Veeco Team v1（本地优先 + 联邦 Org Hub + 飞书轻节点桥接）

- **分支 / Worktree**：`feat/team-federated-v1` -> 汇入 `dev/pc`
- **风险分级**：`L2`（共享核心 `store.py`/`server.py`/`views.js` + 独立新模块 `org-hub/`、`workbench/team*.py`、`static/team.js`）

## 1. 核心架构与自评拍板决策

1. **零侵入个人版基线**：未加入任何组织时，`team_sync_loop` 处于空闲等待（零 Socket / 零外网请求），`/api/state` 仅返回 `team.enabled=false`，个人工作流、界面布局、Notch 计数与性能零变化。
2. **双驱动演进与 SQLite 兼容（`VEECO-COLLAB-003`）**：
   - 本地 SQLite 严格保持 `PRAGMA user_version=5`，新增 4 张 `team_*` 表并在 `lines` 幂等补齐 `org_id / shared_line_id / share_scope`（默认 `personal`），确保随时切回 `master` 无损启动。
   - 自托管 `org-hub/` 使用 Node 24 内置 `node:sqlite` WAL 单文件库，并前置封死两个真实运维隐患：**数据目录独占锁文件 `.org-hub.lock`**（阻止多容器/NFS 误挂载损库）与 **`VACUUM INTO` 安全热备接口**；节点在线态与心跳留在内存 `Map`，避免高频写盘锁竞争。
3. **零第三方依赖节点签名鉴权**：采用每节点 256-bit 密钥（本机 `0600` 文件 `team-node-key.json`，永不入 SQLite/API）+ `HMAC-SHA256` 规范请求签名（±300s 防重放窗口），兼容全平台 Python 3.11+ 与 Node 24+，同时保留 `auth_scheme` / `pubkey_b64` 字段支持后续无缝升级 Ed25519。
4. **安全与防打扰默认策略**：
   - 个人私有线（`share_scope != 'org_shared'`）发起跨人询问本地硬拦截 `403`，入站只读提炼器严格限定 `WHERE share_scope='org_shared' AND org_id=?`，物理隔离个人私有笔记与任务。
   - 出站脱敏器自动剥离本机路径（`/Users/...`、`/home/...`）与密钥模式；默认 `auto_send_inquiry=0`（发前轻确认），且一旦命中高敏密钥强制拦截为 `draft_confirm`。
   - `tasks.wake` 超时回退：等待中任务到期自动取消在途询问并降级为本机 `agent_question`，绝不无限挂起。
5. **飞书优先（Feishu-First）轻节点**：`org-hub/feishu_bridge.mjs` 支持将未装 Veeco 的同事注册为 `feishu_virtual` 成员，自动生成飞书交互卡片 2.0，并通过 `verification_token` + 卡片动作 HMAC + 操作人 `feishu_open_id` 三重校验防止群转发代点。

## 2. 验证证据

- **Org Hub Node 单测**：`node --test org-hub/hub.test.mjs` — 3/3 通过（全链路组织/邀请/RBAC/职能路由/WSS/离线信箱/跳数防环/飞书虚拟成员防伪造回调/独占锁与 `VACUUM INTO` 热备）。
- **Python 双节点端到端 & 单元回归**：`tests/test_team.py` — 4/4 通过（含真实 `org-hub/server.mjs` 子进程 + Node A / Node B 双隔离库完整 A2A 提问 → 脱敏 → 仅命中共享线笔记、零泄露私有线笔记 → 乐观锁拍板 → 自动唤醒原任务）。
- **全仓统一门禁**：`bash scripts/verify.sh --ci` — 全量通过（含 Python/JS 语法、三端静态白名单一致性、严格 CSP 与零裸 `<select>`、全量 Node & Python 单测）。
- **信息架构升级（主菜单独立多菜单工作台）**：将团队协作从「接入与设置」弹窗迁出，升级为左侧主导航栏（`#nav`）及移动端抽屉的一级菜单「团队协作」（带待拍板角标与专属 `ICONS.users` 图标），提供全屏双栏多菜单管理工作台（`协作工作流`：协同收件箱 / 共享工作线；`组织管理`：成员与角色 / 职能路由 / 连接与策略），未加入组织时展示全宽双栏引导页，页头操作统一上收 `#appTitlebar`。
- **真图视觉自检（Headless Playwright）**：实测桌面浅色/暗色（Onboarding、协同收件箱、成员与角色、共享工作线）与移动端 `390×844` 横向胶囊子菜单，确认 `set-sec-team` 已从设置面板移除、零控制台报错、零裸 `<select>`、零内联 `style`、零水平溢出。
- **一键连接飞书 + 自动托管本地 Hub + 视觉重塑（v1.1）**：
  - 后端新增 `team_client.ensure_local_org_hub()` 与 `POST /api/team/connect/feishu`：点击「一键连接飞书」自动复用本机飞书登录态或发起 OAuth / 企业应用凭证校验，并在后台静默拉起内置 `org-hub/server.mjs`（无需用户手敲启动命令或填 Hub 地址），同步绑定成员 `feishu_open_id`。
  - 前端在未接入团队时于左侧边栏底部增加极简「连接飞书」快捷入口（可关闭，接入后自动隐藏）；团队引导页重构为居中编辑式舞台，彻底移除 CLI 启动命令、默认 Hub 地址与原始 `URLError` 等过程技术信息，高级连接详情收拢至「飞书与策略」底部的默认折叠区；已接入工作台采用去嵌套边框的分组列表、成员首字母头像与在线状态点。
  - `tests/test_team.py` 扩展至 5/5、`bash scripts/verify.sh --ci` 377 条 Python 单测 + 全量 Node 单测全绿，Playwright 实测桌面浅/暗色与移动端 `390×844` 零溢出、零裸 `<select>`、一键点击实机连通飞书进入工作台。
- **连接飞书后的冷启动引导 + 飞书通讯录搜索导入 + 本地 3 秒拍板演练**：
  - 针对「点击连接飞书直接进入空收件箱后不知道下一步做什么」的冷启动断层，在「协同收件箱」顶部增加 3 步交互式启动清单（① 行内一键为现有本地工作线开启共享；② 从飞书通讯录一键搜索导入同事，告别手填 `ou_...`；③ 一键生成纯本地演练卡体验 3 秒拍板或直接发起提问），3 步全完成后自动收起。
  - 后端新增 `ceo_channels.search_feishu_contacts()` 与 `GET /api/team/feishu/contacts`（调用已授权 `lark-cli contact +search-user --as user --exclude-external-users`，进程外执行、自动去重并排除本人/未激活账号），以及 `team.create_demo_inbound_inquiry()` 与 `POST /api/team/inquiries/demo`（`demo_inq_*` 幂等且拍板/关闭绝不入 `team_outbox`、零外发风险）。
  - `tests/test_team.py` 扩展至 7/7、`bash scripts/verify.sh --ci` 379 条 Python 单测 + 35 条 Node 单测全绿；Playwright 实测暗色引导卡、飞书通讯录选人弹窗、浅色演练卡拍板闭环与移动端 `390×844` 均零报错、零裸 `<select>`、零内联样式、零水平溢出。
